"""Portable paths and tools shared by local offline verification scripts."""

import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def evidence_dir(root=ROOT):
    output = root / "docs" / "offline-evidence"
    (output / "screenshots").mkdir(parents=True, exist_ok=True)
    return output


def browser_launch_options():
    options = {"headless": True}
    executable = os.environ.get("OFFLINE_CHROMIUM")
    if executable:
        path = Path(executable).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"OFFLINE_CHROMIUM is not a browser executable: {path}")
        options["executable_path"] = str(path)
    # Otherwise Playwright selects the browser installed for this platform.
    if getattr(os, "geteuid", lambda: -1)() == 0:
        options["args"] = ["--no-sandbox"]
    return options


def npm_executable():
    executable = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not executable:
        raise FileNotFoundError("Node.js/npm is required for frontend verification; npm was not found on PATH")
    return executable
