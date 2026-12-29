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
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from update_standalone import (
    check_installation,
    git_read,
    install_path,
    studio_running,
    update_lock,
)

# Use the verified PyPI lock for cryptography. Pillow's security fix is pre-release.
RUNTIME_REVISION = "fa185a013869e0c6199a4003614580cc3914bb40"
# python-pillow/Pillow run 52039858116, commit 83ce0fe3c6169cf12a3571c84960f2cf5129e8b0.
PILLOW_ARTIFACT = "repos/python-pillow/Pillow/actions/artifacts/17949218733/zip"
PILLOW_ARCHIVE_SHA256 = "2e418f94a1ad3d318da59e5171d531361164daf9dae1744c039ee7b15309abc0"
PILLOW_WHEEL_SHA256 = "39788ff0c6ad00a1ea8a16461a3e75d8d3631fcf63124b18ebdf3e776da76bba"
IMAGINGMATH_SHA256 = "ac24eedf32727a69474dd0b3429ad8fef103ea1c957f90de6966e013b4e5137b"
SITE_PACKAGES = Path("runtime/site-packages")
UPGRADES = {
    # Package name: previous versions, updated version, import name, wheel tag.
    "cryptography": (("45.0.7",), "50.0.2", "cryptography", "cp311-abi3-win_amd64"),
    "pillow": (("11.3.0", "13.0.0"), "13.1.0.dev0", "PIL", "cp312-cp312-win_amd64"),
}
TARGETS = {name: upgrade[1] for name, upgrade in UPGRADES.items()}

RUNTIME_PROBE = """
import hashlib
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
from PIL import Image, _imaging, _imagingmath

for module in (cffi, cryptography, PIL, _rust, _imaging, _imagingmath):
    assert Path(module.__file__).resolve().is_relative_to(packages), module.__name__
assert int(cffi.__version__.split(".")[0]) >= 2, "This update requires CFFI 2 or newer."
cffi.FFI()
assert json.loads(sys.argv[2]) == {"cryptography": cryptography.__version__, "pillow": PIL.__version__}
if PIL.__version__ == sys.argv[3]:
    # Multiple nightly builds share a version number. Check the actual patched extension.
    assert hashlib.sha256(Path(_imagingmath.__file__).read_bytes()).hexdigest() == sys.argv[4], (
        "Unexpected Pillow ImageMath extension"
    )

challenge = sys.stdin.read()
message = b"studio-runtime-update-test"
if challenge:
    key, token = json.loads(challenge)
    assert Fernet(key.encode()).decrypt(token.encode()) == message
else:
    key = Fernet.generate_key()
    print(json.dumps([key.decode(), Fernet(key).encrypt(message).decode()]))

for fmt in ("JPEG", "PNG", "WEBP", "GIF"):
    buffer = io.BytesIO()
    Image.new("RGB", (32, 24), "blue").save(buffer, fmt)
    with Image.open(buffer) as image:
        assert image.format == fmt and image.size == (32, 24)
        image.load()
"""


def installed_versions(packages):
    versions = {}
    for name, (previous, target, _, _) in UPGRADES.items():
        dists = list(metadata.distributions(name=name, path=[str(packages)]))
        allowed = (*previous, target)
        if len(dists) != 1 or dists[0].version not in allowed:
            raise ValueError(f"Expected one {name} installation with one of these versions: {', '.join(allowed)}")
        versions[name] = dists[0].version
    return versions


def probe_runtime(root, packages, versions, challenge=""):
    python = install_path(root, "runtime/python/python.exe")
    result = subprocess.run(
        [str(python), "-B", "-I", "-X", "utf8", "-c", RUNTIME_PROBE, str(packages), json.dumps(versions),
         TARGETS["pillow"], IMAGINGMATH_SHA256],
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


def package_manifest(directory, exclude=()):
    """Hash regular files by relative path, excluding only specified top-level packages."""
    manifest = {}
    for path in package_files(directory):
        relative = path.relative_to(directory)
        if relative.parts[0].lower() not in exclude:
            with path.open("rb") as handle:
                manifest[relative.as_posix()] = hashlib.file_digest(handle, "sha256").digest()
    return manifest


def pending_upgrades(versions):
    updates = {name: target for name, target in TARGETS.items() if versions[name] != target}
    return updates, package_entries({name: versions[name] for name in updates})


def verify_preserved_packages(candidate, original, versions):
    updates, previous_entries = pending_upgrades(versions)
    expected = {
        path: digest for path, digest in original.items() if path.partition("/")[0].lower() not in previous_entries
    }
    if package_manifest(candidate, exclude=package_entries(updates)) != expected:
        raise RuntimeError("The staged update changed files outside the selected packages.")
    print(f"Verified {len(expected)} unchanged runtime files.")


def verify_sha256(path, expected):
    with path.open("rb") as handle:
        if hashlib.file_digest(handle, "sha256").hexdigest() != expected:
            raise ValueError(f"Unexpected SHA-256 for {path.name}.")


def stage_pillow(path, local_wheel):
    if local_wheel is not None:
        shutil.copyfile(local_wheel, path)
    else:
        gh = shutil.which("gh")
        if not gh:
            raise ValueError("Install and sign in to GitHub CLI or supply the pinned --pillow-wheel.")
        archive = path.with_name("pillow-windows.zip")
        print("Downloading the pinned Windows build from python-pillow/Pillow.", flush=True)
        with archive.open("xb") as output:
            subprocess.run(
                [gh, "api", "--hostname", "github.com", PILLOW_ARTIFACT],
                stdout=output, check=True, timeout=180,
            )
        verify_sha256(archive, PILLOW_ARCHIVE_SHA256)
        with ZipFile(archive) as package, package.open(path.name) as wheel, path.open("xb") as output:
            shutil.copyfileobj(wheel, output)
    verify_sha256(path, PILLOW_WHEEL_SHA256)


def download_wheels(stage, updates, pillow_wheel=None):
    wheels = []
    for name, version in updates.items():
        tag = UPGRADES[name][3]
        filename = f"{name}-{version}-{tag}.whl"
        path = stage / filename
        if name == "pillow":
            stage_pillow(path, pillow_wheel)
            wheels.append(str(path))
            continue
        lock = tomllib.loads(git_read("show", f"{RUNTIME_REVISION}:uv.lock").decode("utf-8"))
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
        print(f"Downloading {name} {version}.", flush=True)
        with urlopen(wheel["url"], timeout=45) as response, path.open("xb") as handle:
            shutil.copyfileobj(response, handle)
        verify_sha256(path, wheel["hash"].removeprefix("sha256:"))
        wheels.append(str(path))
    return wheels


def build_candidate(stage, packages, previous_versions, pillow_wheel=None):
    updates, previous_entries = pending_upgrades(previous_versions)
    wheels = download_wheels(stage, updates, pillow_wheel)
    built = stage / "updated-wheels"
    subprocess.run(
        [sys.executable, "-B", "-m", "pip", "--isolated", "--disable-pip-version-check", "install", "--no-index",
         "--no-cache-dir", "--no-deps", "--no-compile", "--only-binary=:all:", "--platform", "win_amd64",
         "--implementation", "cp", "--python-version", "3.12", "--abi", "cp312", "--target", str(built),
         *wheels],
        cwd=stage, env={**os.environ, "TEMP": str(stage), "TMP": str(stage), "TMPDIR": str(stage)}, check=True,
    )
    if {path.name.lower() for path in built.iterdir()} != package_entries(updates):
        raise ValueError("The updated wheels have an unexpected package layout.")
    list(package_files(built))

    candidate = stage / "site-packages"
    shutil.copytree(
        packages, candidate,
        ignore=lambda directory, names: [name for name in names if name.lower() in previous_entries]
        if Path(directory) == packages else [],
    )
    shutil.copytree(built, candidate, dirs_exist_ok=True)
    return candidate


def save_runtime_backup(root, backup_dir, stage, packages, original):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    name = f"python-site-packages-before-{stamp}-{uuid4().hex[:8]}.zip"
    target = install_path(root, (backup_dir / name).relative_to(root))
    staged = stage / name
    with ZipFile(staged, "x", compression=ZIP_DEFLATED) as archive:
        for path in package_files(packages):
            archive.write(path, "site-packages/" + path.relative_to(packages).as_posix())
    with ZipFile(staged) as archive:
        names = archive.namelist()
        if len(names) != len(original) or set(names) != {"site-packages/" + path for path in original}:
            raise RuntimeError("The runtime backup file list differs from the original installation.")
        for relative, digest in original.items():
            with archive.open("site-packages/" + relative) as handle:
                if hashlib.file_digest(handle, "sha256").digest() != digest:
                    raise RuntimeError("The runtime backup contents differ from the original installation.")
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
    parser.add_argument("--pillow-wheel", type=Path, help="Use a local copy of the exact verified Pillow wheel.")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("This updater runs on Windows.")
    root = args.install_dir.resolve(strict=True)
    check_installation(root)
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
        original = package_manifest(packages)
        runtime = install_path(root, "runtime")
        with tempfile.TemporaryDirectory(prefix="studio-runtime-update-", dir=runtime) as directory:
            stage = Path(directory)
            candidate = build_candidate(stage, packages, versions, args.pillow_wheel)
            verify_preserved_packages(candidate, original, versions)
            probe_runtime(root, candidate, TARGETS, challenge)
            backup = save_runtime_backup(root, backup_dir, stage, packages, original)
            print(f"Verified all {len(original)} files in the runtime rollback archive.")
            if studio_running(root):
                raise ValueError("Studio started during staging. Stop it and run the updater again.")
            replace_packages(root, candidate, backup, challenge)
    print(f"Installed cryptography {TARGETS['cryptography']} and Pillow {TARGETS['pillow']}.")
    print(f"Runtime rollback archive: {backup}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, BadZipFile) as exc:
        raise SystemExit(f"Studio runtime update stopped: {exc}") from exc
