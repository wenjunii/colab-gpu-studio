"""Update the credits dashboard or backup tools in Windows Studio 0.2.15."""

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import tarfile
import tempfile
import tomllib
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from offline_helpers import ROOT, npm_executable

VERSION = "0.2.15"
# Always identify the package by its original dependency lock, even after a dashboard update.
PACKAGE_REVISION = "c80eaac75a61896e0003784b0d80e0a1ae180745"
CREDITS_REVISION = "9207b36623ee8f555e9bf4f534f445bb49563171"
BACKEND_FILES = (
    "api/app/main.py",
    "api/app/compute_routes.py",
    "api/app/gpu/ccu.py",
    "api/app/gpu/colab.py",
)
WEB_INDEX = "web/dist/index.html"
BACKUP_FILES = ("scripts/backup.py", "backup.bat")


class DashboardUpdateNeeded(ValueError):
    """A compatible package lacks part of the credits dashboard."""


def git_read(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def install_path(root, relative):
    """Check every component before reading or replacing a managed path."""
    path = root
    for part in Path(relative).parts:
        path /= part
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f"Update path contains a link: {path}")
    return path


def check_installation(root):
    expected_header = f"Colab GPU Studio {VERSION} standalone build"
    build_info = install_path(root, "BUILD_INFO.txt").read_text(encoding="utf-8-sig").splitlines()
    source = tomllib.loads(git_read("show", f"{PACKAGE_REVISION}:pyproject.toml").decode("utf-8"))
    if not build_info or build_info[0].strip() != expected_header or source["project"]["version"] != VERSION:
        raise ValueError(f"This updater requires the Studio {VERSION} source and standalone package.")
    installed_lock = install_path(root, "requirements.lock").read_bytes()
    source_lock = git_read("show", f"{PACKAGE_REVISION}:requirements.lock")
    if installed_lock.replace(b"\r\n", b"\n") != source_lock.replace(b"\r\n", b"\n"):
        raise ValueError("The installed Python dependency lock differs from the original package lock.")
    for relative in ("Colab-GPU-Studio.exe", "runtime/python/python.exe", WEB_INDEX, *BACKEND_FILES):
        if not install_path(root, relative).is_file():
            raise ValueError(f"Missing standalone file: {relative}")


def studio_running(root):
    # PowerShell is used only to look up the packaged launcher and Python processes.
    query = (
        "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
        "ConvertTo-Json -Compress -InputObject @(Get-CimInstance Win32_Process -Filter "
        "\"Name='Colab-GPU-Studio.exe' OR Name='python.exe' OR Name='pythonw.exe'\" "
        "-ErrorAction Stop | Select-Object ProcessId,ExecutablePath)"
    )
    result = subprocess.check_output(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", query], encoding="utf-8-sig",
    )
    return any(
        process["ProcessId"] != os.getpid() and process.get("ExecutablePath")
        and Path(process["ExecutablePath"]).is_relative_to(root)
        for process in json.loads(result)
    )


def dashboard_files(root):
    """Inspect only the bundles referenced by the active page and their API support."""
    html = install_path(root, WEB_INDEX).read_text(encoding="utf-8")
    assets = sorted({
        "web/dist" + path
        for path in re.findall(r'["\'](/assets/index-[A-Za-z0-9_-]+\.(?:js|css))["\']', html)
    })
    javascript = [name for name in assets if name.endswith(".js")]
    if len(javascript) != 1 or not any(name.endswith(".css") for name in assets):
        raise DashboardUpdateNeeded("Expected one dashboard script and at least one stylesheet.")
    for name in assets:
        path = install_path(root, name)
        if not path.is_file() or not path.stat().st_size:
            raise DashboardUpdateNeeded(f"Missing or empty dashboard file: {name}")

    bundle = install_path(root, javascript[0]).read_bytes()
    routes = install_path(root, "api/app/compute_routes.py").read_bytes()
    backend = install_path(root, "api/app/main.py").read_bytes()
    missing = []
    if b"/api/gpu/compute/credits?" not in bundle or b"/compute/credits" not in routes:
        missing.append("Colab balance check")
    if b"monthly_estimated_units" not in bundle or b"monthly_estimated_units" not in backend:
        missing.append("rolling CU estimates")
    if missing:
        raise DashboardUpdateNeeded(f"Missing dashboard support for {', '.join(missing)}.")
    return (*BACKEND_FILES, *assets, WEB_INDEX)


def build_update(stage, revision):
    archive = stage / "source.zip"
    subprocess.run(
        ["git", "archive", "--format=zip", f"--output={archive}", revision, "web", *BACKEND_FILES],
        cwd=ROOT, check=True,
    )
    with ZipFile(archive) as package:
        package.extractall(stage)
    npm = npm_executable()
    web = stage / "web"
    command = [npm, "--prefix", str(web), "--cache", str(stage / "npm-cache"), "--no-update-notifier"]
    env = {
        **os.environ,
        "TEMP": str(stage),
        "TMP": str(stage),
        "TMPDIR": str(stage),
        "NODE_COMPILE_CACHE": str(stage / "node-compile-cache"),
    }
    subprocess.run([*command, "ci", "--no-audit", "--no-fund"], cwd=stage, env=env, check=True)
    subprocess.run([*command, "run", "build"], cwd=stage, env=env, check=True)

    for name in BACKEND_FILES:
        compile((stage / name).read_bytes(), name, "exec")
    return dashboard_files(stage)


def replace_file(path, contents):
    pending = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".studio-update-", delete=False) as output:
            pending = Path(output.name)
            output.write(contents)
        pending.replace(path)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


@contextmanager
def update_lock(root):
    import msvcrt

    backup_dir = install_path(root, "backups")
    backup_dir.mkdir(exist_ok=True)
    lock_path = install_path(root, "backups/standalone-update.lock")
    with lock_path.open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError("Another update is using this installation.") from exc
        yield backup_dir


def apply_update(root, stage, relatives):
    with update_lock(root) as backup_dir:
        if studio_running(root):
            raise ValueError("Studio started during the build. Stop it and run the update again.")
        if replace_update(root, stage, relatives, backup_dir):
            print(f"Start Studio with {root / 'start.bat'}.")
        else:
            print("The installed credits update is already current.")


def changed_files(root, source, relatives):
    changes = {}
    for name in relatives:
        path = install_path(root, name)
        previous = path.read_bytes() if path.exists() else None
        updated = (source / name).read_bytes()
        if previous != updated:
            changes[name] = (previous, updated)
    return changes


def replace_update(root, stage, relatives, backup_dir):
    changes = changed_files(root, stage, relatives)
    if not changes:
        return False

    originals = {name: previous for name, (previous, _) in changes.items() if previous is not None}
    backup_notice = ""
    if originals:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        backup_path = backup_dir / f"standalone-code-{stamp}-{uuid4().hex[:8]}.zip"
        with ZipFile(backup_path, "x", compression=ZIP_DEFLATED) as backup:
            for name, previous in originals.items():
                backup.writestr(name, previous)
        backup_notice = f" Rollback copy: {backup_path}"

    replaced = []
    try:
        for name, (_, updated) in changes.items():
            path = install_path(root, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            replaced.append(name)
            replace_file(path, updated)
            if path.read_bytes() != updated:
                raise OSError(f"Installed file could not be verified: {name}")
    except (OSError, ValueError, KeyboardInterrupt) as exc:
        failed = []
        for name in reversed(replaced):
            try:
                path = install_path(root, name)
                previous = changes[name][0]
                current = path.read_bytes() if path.exists() else None
                if current == previous:
                    continue
                if previous is None:
                    path.unlink(missing_ok=True)
                else:
                    replace_file(path, previous)
            except (OSError, ValueError):
                failed.append(name)
        result = f"Failed to restore {', '.join(failed)}." if failed else "Previous files were restored."
        raise RuntimeError(result + backup_notice) from exc

    print(f"Updated {len(changes)} installed files.{backup_notice}")
    return True


def check_backup_recovery(stage, python):
    sample = stage / "recovery-check"
    sample.mkdir()
    database = sample / "studio.db"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TABLE example (value TEXT)")
        connection.execute("INSERT INTO example VALUES ('sample setting')")
        connection.commit()
    media = sample / "example.txt"
    media.write_text("Sample media", encoding="utf-8")
    files = {"studio.db": database, "assets/example.txt": media}

    archive_path = sample / "example.tgz"
    with tarfile.open(archive_path, "w:gz") as archive:
        for name, path in files.items():
            archive.add(path, arcname=name)
    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    recovered = sample / "recovered"
    subprocess.run(
        [
            str(python), "-I", "-B", "-X", "utf8", str(stage / "scripts/backup.py"),
            "--verify", str(archive_path), "--sha256", digest, "--restore-to", str(recovered),
        ],
        cwd=stage, stdout=subprocess.DEVNULL, timeout=30, check=True,
    )
    for name, path in files.items():
        output = recovered / name
        if not output.is_file() or output.read_bytes() != path.read_bytes():
            raise ValueError("The staged backup script did not recover the sample database and media.")


def update_backup_tools(root, check):
    if check:
        changes = changed_files(root, ROOT, BACKUP_FILES)
        if changes:
            print(f"Backup tools to install or update: {', '.join(changes)}.")
        else:
            print("The installed backup tools are already current.")
        return

    with tempfile.TemporaryDirectory(prefix="studio-backup-update-") as directory:
        stage = Path(directory)
        for name in BACKUP_FILES:
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)

        python = install_path(root, "runtime/python/python.exe")
        check_backup_recovery(stage, python)

        with update_lock(root) as backup_dir:
            if not replace_update(root, stage, BACKUP_FILES, backup_dir):
                print("The installed backup tools are already current.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install-dir", type=Path, default=Path.home() / "Apps/Colab-GPU-Studio")
    parser.add_argument("--backup-tools", action="store_true", help="Update the backup launcher and recovery tools.")
    parser.add_argument("--check", action="store_true", help="Inspect installed features without building or updating.")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("This updater runs on Windows.")
    root = args.install_dir.resolve(strict=True)
    check_installation(root)
    if args.backup_tools:
        update_backup_tools(root, args.check)
        return
    active = studio_running(root)
    if args.check:
        print(f"Compatible Studio {VERSION} at {root}. Status: {'running' if active else 'stopped'}.")
        try:
            dashboard_files(root)
        except DashboardUpdateNeeded as exc:
            print(f"Dashboard update available. {exc}")
        else:
            print("Detected the Colab balance check and rolling CU estimates.")
        return
    if active:
        raise ValueError("Stop the Studio launcher and its workers before updating.")
    print(f"Building the credits update from Git commit {CREDITS_REVISION[:12]}.", flush=True)
    with tempfile.TemporaryDirectory(prefix="studio-standalone-update-") as directory:
        stage = Path(directory)
        relatives = build_update(stage, CREDITS_REVISION)
        apply_update(root, stage, relatives)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"Studio update stopped: {exc}") from exc
