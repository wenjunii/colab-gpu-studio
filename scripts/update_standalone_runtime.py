"""Upgrade the bundled Python libraries in Windows Studio 0.2.15."""

import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from update_standalone import (
    CREDITS_REVISION,
    check_installation,
    git_read,
    install_path,
    studio_running,
    update_lock,
)

# Use the lock from the verified runtime update, even after the source lock changes.
RUNTIME_REVISION = "d27c67614bc8e9f4de30f8356bf6b363c184cd79"
SITE_PACKAGES = Path("runtime/site-packages")
UPGRADES = {
    # Package name: original version, updated version, import name, wheel tag.
    "cryptography": ("45.0.7", "50.0.2", "cryptography", "cp311-abi3-win_amd64"),
    "pillow": ("11.3.0", "13.0.0", "PIL", "cp312-cp312-win_amd64"),
}
TARGETS = {name: upgrade[1] for name, upgrade in UPGRADES.items()}

RUNTIME_PROBE = """
import io
import json
import sys
import sysconfig
from pathlib import Path

assert sys.version_info[:2] == (3, 12) and sysconfig.get_platform() == "win-amd64", (
    "The runtime update requires the bundled 64-bit CPython 3.12."
)
packages = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(packages))
import cffi
import cryptography
import PIL
from cryptography.fernet import Fernet
from cryptography.hazmat.bindings import _rust
from PIL import Image, _imaging

for module in (cffi, cryptography, PIL, _rust, _imaging):
    assert Path(module.__file__).resolve().is_relative_to(packages), module.__name__
assert int(cffi.__version__.split(".")[0]) >= 2, "This update requires CFFI 2 or newer."
cffi.FFI()
assert json.loads(sys.argv[2]) == {"cryptography": cryptography.__version__, "pillow": PIL.__version__}

challenge = sys.stdin.read()
message = b"studio-runtime-update-test"
if challenge:
    key, token = json.loads(challenge)
    assert Fernet(key.encode()).decrypt(token.encode()) == message
else:
    key = Fernet.generate_key()
    print(json.dumps([key.decode(), Fernet(key).encrypt(message).decode()]))

buffer = io.BytesIO()
Image.new("RGB", (32, 24), "blue").save(buffer, "WEBP")
with Image.open(buffer) as image:
    assert image.format == "WEBP" and image.size == (32, 24)
    image.load()
"""


def installed_versions(packages):
    versions = {}
    for name, (original, target, _, _) in UPGRADES.items():
        dists = list(metadata.distributions(name=name, path=[str(packages)]))
        if len(dists) != 1 or dists[0].version not in (original, target):
            raise ValueError(f"Expected one {name} installation at version {original} or {target}.")
        versions[name] = dists[0].version
    return versions


def probe_runtime(root, packages, versions, challenge=""):
    python = install_path(root, "runtime/python/python.exe")
    result = subprocess.run(
        [str(python), "-B", "-I", "-X", "utf8", "-c", RUNTIME_PROBE, str(packages), json.dumps(versions)],
        cwd=packages, input=challenge, capture_output=True, encoding="utf-8", timeout=30,
    )
    if result.returncode:
        raise RuntimeError(f"Bundled Python check failed in {packages}\n{result.stderr.strip()}")
    return result.stdout.strip()


def package_files(directory):
    for path in directory.iterdir():
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f"Runtime contains a linked path: {path}")
        if stat.S_ISDIR(info.st_mode):
            yield from package_files(path)
        elif stat.S_ISREG(info.st_mode):
            yield path
        else:
            raise ValueError(f"Unexpected file type in the runtime: {path}")


def package_entries(versions):
    return {
        entry
        for name, version in versions.items()
        for entry in (UPGRADES[name][2].lower(), f"{name}-{version}.dist-info")
    }


def download_wheels(stage):
    lock = tomllib.loads(git_read("show", f"{RUNTIME_REVISION}:uv.lock").decode("utf-8"))
    wheels = []
    for name, (_, version, _, tag) in UPGRADES.items():
        filename = f"{name}-{version}-{tag}.whl"
        matches = [
            wheel for package in lock["package"]
            if package["name"] == name and package["version"] == version
            for wheel in package["wheels"] if urlsplit(wheel["url"]).path.endswith("/" + filename)
        ]
        if len(matches) != 1:
            raise ValueError(f"Could not find the Windows wheel in the verified lock: {filename}")
        wheel = matches[0]
        location = urlsplit(wheel["url"])
        if location.scheme != "https" or location.hostname != "files.pythonhosted.org":
            raise ValueError(f"Unexpected wheel download URL for {filename}.")
        path = stage / filename
        print(f"Downloading {name} {version}.", flush=True)
        with urlopen(wheel["url"], timeout=45) as response, path.open("xb") as handle:
            shutil.copyfileobj(response, handle)
        with path.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        if "sha256:" + digest != wheel["hash"]:
            raise ValueError(f"Wheel hash differs from the verified lock: {filename}")
        wheels.append(str(path))
    return wheels


def build_candidate(stage, packages, previous_versions):
    wheels = download_wheels(stage)
    built = stage / "updated-wheels"
    subprocess.run(
        [sys.executable, "-B", "-m", "pip", "--isolated", "--disable-pip-version-check", "install", "--no-index",
         "--no-cache-dir", "--no-deps", "--no-compile", "--only-binary=:all:", "--platform", "win_amd64",
         "--implementation", "cp", "--python-version", "3.12", "--abi", "cp312", "--target", str(built),
         *wheels],
        cwd=stage, env={**os.environ, "TEMP": str(stage), "TMP": str(stage), "TMPDIR": str(stage)}, check=True,
    )
    if {path.name.lower() for path in built.iterdir()} != package_entries(TARGETS):
        raise ValueError("The updated wheels have an unexpected package layout.")
    list(package_files(built))

    previous_entries = package_entries(previous_versions)
    candidate = stage / "site-packages"
    shutil.copytree(
        packages, candidate,
        ignore=lambda directory, names: [name for name in names if name.lower() in previous_entries]
        if Path(directory) == packages else [],
    )
    shutil.copytree(built, candidate, dirs_exist_ok=True)
    return candidate


def save_runtime_backup(root, backup_dir, stage, packages, files):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    name = f"python-site-packages-before-{stamp}-{uuid4().hex[:8]}.zip"
    target = install_path(root, (backup_dir / name).relative_to(root))
    staged = stage / name
    with ZipFile(staged, "x", compression=ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, "site-packages/" + path.relative_to(packages).as_posix())
    with ZipFile(staged) as archive:
        if archive.testzip() is not None:
            raise RuntimeError("The runtime backup failed verification.")
    staged.rename(target)
    return target


def replace_packages(root, candidate, backup, challenge):
    packages = install_path(root, SITE_PACKAGES)
    candidate = install_path(root, candidate.relative_to(root))
    # Keep the original directory outside staging until the installed packages pass their check.
    previous = install_path(root, backup.with_suffix("").relative_to(root))
    if previous.exists():
        raise ValueError(f"The runtime recovery path is in use: {previous}")
    try:
        packages.rename(previous)
        candidate.rename(packages)
        probe_runtime(root, packages, TARGETS, challenge)
    except BaseException as exc:
        if not previous.exists():
            raise
        try:
            if packages.exists():
                packages.rename(candidate)
            previous.rename(packages)
        except OSError as restore_error:
            raise RuntimeError(
                f"Could not restore the previous packages from {previous}. Backup: {backup}"
            ) from restore_error
        raise RuntimeError(f"Previous Python packages restored. {exc}") from exc

    try:
        previous.rename(candidate.with_name("previous-site-packages"))
    except OSError:
        print(f"The verified update is installed. The previous directory is available at {previous}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install-dir", type=Path, default=Path.home() / "Apps/Colab-GPU-Studio")
    parser.add_argument("--check", action="store_true", help="Report installed and target versions without updating.")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("This updater runs on Windows.")
    root = args.install_dir.resolve(strict=True)
    check_installation(root, CREDITS_REVISION)
    packages = install_path(root, SITE_PACKAGES)
    versions = installed_versions(packages)
    challenge = probe_runtime(root, packages, versions)
    for name, installed in versions.items():
        print(f"{name} {installed} (target {TARGETS[name]})")
    active = studio_running(root)
    if args.check:
        print(f"Studio at {root} is {'running' if active else 'stopped'}.")
        return
    if versions == TARGETS:
        print("The bundled Python libraries are already current.")
        return
    if active:
        raise ValueError("Stop the Studio launcher and its workers before updating.")

    with update_lock(root) as backup_dir:
        if installed_versions(packages) != versions:
            raise RuntimeError("The installed packages changed. Run the updater again.")
        files = list(package_files(packages))
        runtime = install_path(root, "runtime")
        with tempfile.TemporaryDirectory(prefix="studio-runtime-update-", dir=runtime) as directory:
            stage = Path(directory)
            candidate = build_candidate(stage, packages, versions)
            probe_runtime(root, candidate, TARGETS, challenge)
            backup = save_runtime_backup(root, backup_dir, stage, packages, files)
            if studio_running(root):
                raise ValueError("Studio started during staging. Stop it and run the updater again.")
            replace_packages(root, candidate, backup, challenge)
    print(f"Installed cryptography {TARGETS['cryptography']} and Pillow {TARGETS['pillow']}.")
    print(f"Runtime rollback archive: {backup}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"Studio runtime update stopped: {exc}") from exc
