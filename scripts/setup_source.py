"""Install the locked source dependencies and build the Studio frontend."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from offline_helpers import ROOT, npm_executable


def configure_pillow(env, scratch):
    """Use the static vcpkg codecs for the temporary Pillow source pin."""
    if not env.get("VCPKG_ROOT"):
        return
    prefix = Path(env["VCPKG_ROOT"]) / "installed" / "x64-windows-static-md"
    for name in ("JPEG_ROOT", "WEBP_ROOT", "ZLIB_ROOT"):
        env.setdefault(name, str(prefix))

    # The static WebP encoder needs SharpYUV at link time on Windows.
    sharp_yuv = Path(env["WEBP_ROOT"]) / "lib/libsharpyuv.lib"
    if sharp_yuv.is_file():
        env["_LINK_"] = f'{env.get("_LINK_", "")} "{sharp_yuv}"'.strip()

    # Recent vcpkg builds name the static library zs.lib. Pillow looks for z.lib.
    zlib = Path(env["ZLIB_ROOT"])
    if (zlib / "lib/zs.lib").is_file():
        staging = scratch / "zlib"
        (staging / "lib").mkdir(parents=True)
        (staging / "include").mkdir()
        shutil.copyfile(zlib / "lib/zs.lib", staging / "lib/z.lib")
        for header in ("zlib.h", "zconf.h"):
            shutil.copyfile(zlib / "include" / header, staging / "include" / header)
        env["ZLIB_ROOT"] = str(staging)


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
        if os.name == "nt":
            configure_pillow(env, cache)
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
