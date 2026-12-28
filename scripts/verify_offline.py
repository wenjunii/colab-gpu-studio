"""Verify Studio with mock servers and no Google credentials."""

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from offline_helpers import ROOT, evidence_dir, npm_executable

OUT = ROOT / "docs/offline-evidence"
COMPUTE_TESTS = (
    "tests/gpu/test_colab_credits.py",
    "tests/gpu/test_ccu_reconciliation.py",
    "tests/gpu/test_colab_contract.py",
    "tests/gpu/test_drive_account_binding.py",
    "tests/gpu/test_v020_app_wiring.py",
    "tests/test_local_scripts.py",
)
AUDIT_COUNTERS = (
    "real_runtime_create_count",
    "real_runtime_delete_count",
    "real_mcp_call_count",
    "real_colab_oauth_call_count",
)


def clean_environment(scratch):
    prefixes = ("GOOGLE_", "GPU_", "STUDIO_", "DATABASE_", "DATA_", "ENCRYPTION_", "SESSION_", "ATELIER_")
    overrides = {
        "GPU_REAL_ENABLED": "0",
        "GPU_STORAGE": "local",
        "ENVIRONMENT": "offline-test",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONOPTIMIZE": "",
        "TEMP": scratch,
        "TMP": scratch,
        "TMPDIR": scratch,
        "npm_config_cache": str(Path(scratch) / "npm-cache"),
        "npm_config_update_notifier": "false",
    }
    replaced = {key.upper() for key in overrides}
    env = {
        key: value for key, value in os.environ.items()
        if not key.upper().startswith(prefixes) and key.upper() not in replaced
    }
    return {**env, **overrides}


def run(command, env, log):
    with log.open("w", encoding="utf-8") as handle:
        result = subprocess.run(command, cwd=ROOT, env=env, stdout=handle, stderr=subprocess.STDOUT)
    if result.returncode:
        print(log.read_text(encoding="utf-8", errors="replace")[-12000:])
        raise RuntimeError(f"check failed: {command}; log={log}")
    print(f"PASS {command}; log={log}", flush=True)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def browser_group(fault, checks, env):
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    audit_name = "fault-network-audit.json" if fault else "normal-network-audit.json"
    env = {
        **env,
        "OFFLINE_BROWSER_BASE": base,
        "STUDIO_OFFLINE_AUDIT_PATH": str(OUT / audit_name),
    }
    command = [sys.executable, "scripts/offline_server.py", "--port", str(port)]
    if fault:
        command.append("--fail-first-start")
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace", dir=env["TMP"]) as output:
        server = subprocess.Popen(command, cwd=ROOT, env=env, stdout=output, stderr=subprocess.STDOUT)
        try:
            # Cold imports on Windows can be slow immediately after a frontend build.
            deadline = time.monotonic() + (60 if sys.platform == "win32" else 25)
            with httpx.Client(trust_env=False, timeout=1) as client:
                while True:
                    if server.poll() is not None:
                        output.seek(0)
                        raise RuntimeError("demo server exited: " + output.read()[-4000:])
                    try:
                        health = client.get(base + "/api/health")
                        if health.is_success and health.json().get("application") == "colab-gpu-studio":
                            break
                    except (httpx.HTTPError, ValueError):
                        pass
                    if time.monotonic() > deadline:
                        raise RuntimeError("demo readiness timed out")
                    time.sleep(0.1)
            for script in checks:
                run([sys.executable, f"scripts/{script}.py"], env, OUT / f"{script}.log")
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)
    return audit_name


def read_audit(name):
    report = json.loads((OUT / name).read_text(encoding="utf-8"))
    if report.get("blocked_attempts") != [] or any(report.get(key) != 0 for key in AUDIT_COUNTERS):
        raise RuntimeError(f"{name} records network activity or is incomplete")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compute", action="store_true", help="Run the focused Compute checks on Windows or Linux")
    args = parser.parse_args(argv)
    if sys.platform == "win32" and not args.compute:
        parser.error("Use --compute on Windows. The full suite requires Linux or WSL.")

    evidence_dir()
    audit_files = ("network-audit.json", "normal-network-audit.json", "fault-network-audit.json")
    # Clear pass markers before checking dependencies so a failed run cannot reuse old results.
    for name in ("verification-run.json", "compute-browser-report.json", *audit_files):
        (OUT / name).unlink(missing_ok=True)
    npm = npm_executable()
    scope = "compute" if args.compute else "full"
    with tempfile.TemporaryDirectory(prefix="studio-verify-") as scratch:
        env = clean_environment(scratch)
        run(
            [sys.executable, "-m", "ruff", "check", "--no-cache", "api", "tests",
             "scripts/verify_offline.py", "scripts/offline_compute_browser_check.py", "scripts/offline_server.py",
             "scripts/setup_source.py", "scripts/offline_helpers.py", "scripts/update_standalone.py",
             "scripts/standalone_dashboard_check.py", "scripts/update_standalone_runtime.py",
             "scripts/sync_github.py", "scripts/backup.py"],
            env, OUT / "ruff.log",
        )
        tests = COMPUTE_TESTS if args.compute else ()
        run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
             "--basetemp", str(Path(scratch) / "pytest"), *tests],
            env, OUT / "pytest.log",
        )
        for command, log in (
            ("test:contract", "frontend-contract.log"),
            ("test", "frontend-tests.log"),
            ("build", "frontend-build.log"),
        ):
            run([npm, "--prefix", "web", "run", command], env, OUT / log)

        normal_checks = ["offline_compute_browser_check"]
        if not args.compute:
            normal_checks.insert(0, "offline_browser_check")
        audits = ["network-audit.json", browser_group(False, normal_checks, env)]
        if not args.compute:
            audits.append(browser_group(True, ["offline_attempt_browser_check", "offline_list_browser_check"], env))
        verified_audits = {name: read_audit(name) for name in audits}

    report = {"passed": True, "scope": scope, "fresh_servers": len(audits) - 1, "audits": verified_audits}
    (OUT / "verification-run.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"PASS: {scope} offline verification with zero network attempts", flush=True)


if __name__ == "__main__":
    main()
