"""Install the locked source dependencies and build the Studio frontend."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from offline_helpers import ROOT, npm_executable


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", help="Also install the tools for offline verification.")
    args = parser.parse_args()
    if sys.version_info < (3, 11):
        parser.error("Python 3.11 or newer is required.")
    uv = shutil.which("uv")
    if uv is None:
        parser.error("uv was not found on PATH. See the source setup in README.md.")
    npm = npm_executable()

    venv = ROOT / ".venv"
    venv_python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python = venv_python if venv_python.is_file() else Path(sys.executable)
    sync = [uv, "sync", "--locked", "--no-cache", "--no-python-downloads", "--inexact", "--python", str(python)]
    if args.test:
        sync += ["--extra", "test"]

    with tempfile.TemporaryDirectory(prefix="studio-source-") as scratch:
        cache = Path(scratch)
        env = {
            **os.environ,
            "UV_PROJECT_ENVIRONMENT": str(venv),
            "TEMP": scratch,
            "TMP": scratch,
            "TMPDIR": scratch,
            "NODE_COMPILE_CACHE": str(cache / "node-compile-cache"),
        }
        frontend = [npm, "--prefix", "web", "--cache", str(cache / "npm-cache"), "--no-update-notifier"]
        subprocess.run(sync, cwd=ROOT, env=env, check=True)
        subprocess.run([*frontend, "ci", "--include=dev", "--no-audit", "--no-fund"], cwd=ROOT, env=env, check=True)
        subprocess.run([*frontend, "run", "build"], cwd=ROOT, env=env, check=True)

    print("Source dependencies and frontend are ready.")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"Setup stopped after {Path(exc.cmd[0]).name} exited with status {exc.returncode}.") from exc
    except OSError as exc:
        raise SystemExit(f"Setup stopped. {exc}") from exc
