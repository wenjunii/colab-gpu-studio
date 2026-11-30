"""Focused setup and Windows launcher regressions; no app or GPU is started."""

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import venv
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from cryptography.fernet import Fernet

from scripts import offline_helpers

ROOT = Path(__file__).resolve().parents[1]


def read_env(path):
    return dict(line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines())


class SetupTests(unittest.TestCase):
    def run_init(self, output, *args):
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts/init_env.py"), "--output", str(output), *args],
            capture_output=True, text=True, encoding="utf-8",
            env={**os.environ, "PYTHONUTF8": "1"}, check=False,
        )

    def test_private_defaults_and_existing_config_are_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "带空格 config" / ".env"
            result = self.run_init(output)
            self.assertEqual(result.returncode, 0, result.stderr)
            config = read_env(output)
            self.assertEqual(config["SITE_URL"], "http://127.0.0.1:8788")
            self.assertEqual(config["GPU_STORAGE"], "drive")
            self.assertEqual(config["GPU_MODEL_CACHE"], "drive")
            self.assertEqual(config["GPU_REAL_ENABLED"], "0")
            self.assertEqual(config["BIND_IP"], "127.0.0.1")
            self.assertEqual(config["BIND_PORT"], "8788")
            Fernet(config["ENCRYPTION_KEY"].encode())
            for key in ("STUDIO_PASSWORD", "ENCRYPTION_KEY", "SESSION_SECRET", "STUDIO_API_TOKEN", "GPU_AGENT_TOKEN"):
                self.assertNotIn(config[key], result.stdout + result.stderr)
            before = output.read_bytes()
            self.assertNotEqual(self.run_init(output).returncode, 0)
            self.assertEqual(output.read_bytes(), before)

    def test_invalid_site_urls_do_not_create_config(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / ".env"
            for url in ("file:///tmp/app", "http://host:99999", "http://host:0", "http://user:secret@host",
                        "http://host/path", "http://host?query=1", "http://host\nGPU_REAL_ENABLED=1", "http://["):
                with self.subTest(url=url):
                    self.assertNotEqual(self.run_init(output, "--site-url", url).returncode, 0)
                    self.assertFalse(output.exists())

    def test_custom_origin_is_normalized(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / ".env"
            result = self.run_init(output, "--site-url", "https://studio.example/")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(read_env(output)["SITE_URL"], "https://studio.example")

    def test_first_launch_uses_drive_without_logging_secrets(self):
        spec = importlib.util.spec_from_file_location("studio_launcher_test", ROOT / "api/app/launcher.py")
        launcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(launcher)
        with tempfile.TemporaryDirectory() as directory:
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                config = launcher._ensure_env(Path(directory), "127.0.0.1", 18791, None)
            self.assertEqual(config["SITE_URL"], "http://127.0.0.1:18791")
            self.assertEqual(config["GPU_STORAGE"], "drive")
            self.assertEqual(config["GPU_MODEL_CACHE"], "drive")
            self.assertEqual(config["GPU_REAL_ENABLED"], "0")
            for key in ("STUDIO_PASSWORD", "ENCRYPTION_KEY", "SESSION_SECRET"):
                self.assertNotIn(config[key], output.getvalue())
            before = (Path(directory) / ".env").read_bytes()
            launcher._ensure_env(Path(directory), "127.0.0.1", 12345, None)
            self.assertEqual((Path(directory) / ".env").read_bytes(), before)


class OfflineToolTests(unittest.TestCase):
    def test_evidence_directories_can_be_regenerated(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = offline_helpers.evidence_dir(root)
            self.assertEqual(output, root / "docs/offline-evidence")
            self.assertTrue((output / "screenshots").is_dir())
            marker = output / "keep.txt"
            marker.write_text("existing evidence", encoding="utf-8")
            offline_helpers.evidence_dir(root)
            self.assertEqual(marker.read_text(encoding="utf-8"), "existing evidence")

    def test_default_browser_is_selected_by_playwright(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertNotIn("executable_path", offline_helpers.browser_launch_options())

    def test_custom_browser_must_exist(self):
        with tempfile.TemporaryDirectory() as directory:
            browser = Path(directory) / "custom browser.exe"
            with patch.dict(os.environ, {"OFFLINE_CHROMIUM": str(browser)}):
                with self.assertRaises(FileNotFoundError):
                    offline_helpers.browser_launch_options()
                browser.touch()
                self.assertEqual(offline_helpers.browser_launch_options()["executable_path"], str(browser.resolve()))

    def test_missing_npm_does_not_leave_old_success_evidence(self):
        spec = importlib.util.spec_from_file_location("offline_verifier_test", ROOT / "scripts/verify_offline.py")
        verifier = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"offline_helpers": offline_helpers}):
            spec.loader.exec_module(verifier)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            names = ("verification-run.json", "compute-browser-report.json", "network-audit.json",
                     "normal-network-audit.json", "fault-network-audit.json")
            for name in names:
                (output / name).write_text('{"passed": true}', encoding="utf-8")
            with (patch.object(verifier, "OUT", output),
                  patch.object(verifier, "evidence_dir", return_value=output),
                  patch.object(verifier, "npm_executable", side_effect=FileNotFoundError("npm missing"))):
                with self.assertRaises(FileNotFoundError):
                    verifier.main(["--compute"])
            self.assertTrue(all(not (output / name).exists() for name in names))


class RuntimeUpdateTests(unittest.TestCase):
    def setUp(self):
        with patch.dict(sys.modules, {"offline_helpers": offline_helpers}):
            from scripts import update_standalone

        with patch.dict(sys.modules, {"update_standalone": update_standalone}):
            from scripts import update_standalone_runtime

        self.updater = update_standalone_runtime
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="studio runtime "))).resolve()
        self.packages = self.root / self.updater.SITE_PACKAGES
        self.candidate = self.packages.parent / "staging/site-packages"
        self.packages.mkdir(parents=True)
        self.candidate.mkdir(parents=True)
        original = self.packages / "original-package.txt"
        original.write_text("original", encoding="utf-8")
        (self.candidate / "replacement-package.txt").write_text("replacement", encoding="utf-8")
        backup_dir = self.root / "backups"
        backup_dir.mkdir()
        self.backup = self.updater.save_runtime_backup(
            self.root, backup_dir, self.candidate.parent, self.packages, [original],
        )

    def test_failed_verification_restores_the_original_packages(self):
        with patch.object(self.updater, "probe_runtime", side_effect=RuntimeError("cannot import library")):
            with self.assertRaisesRegex(RuntimeError, "Previous Python packages restored"):
                self.updater.replace_packages(self.root, self.candidate, self.backup, "test token")

        self.assertEqual(sorted(path.name for path in self.packages.iterdir()), ["original-package.txt"])
        self.assertTrue((self.candidate / "replacement-package.txt").is_file())
        with ZipFile(self.backup) as archive:
            self.assertEqual(archive.read("site-packages/original-package.txt"), b"original")

    def test_original_packages_survive_if_rollback_is_blocked(self):
        rename = Path.rename

        def refuse_rollback(path, target):
            if path == self.packages and target == self.candidate:
                raise PermissionError("replacement packages are in use")
            return rename(path, target)

        with (
            patch.object(Path, "rename", refuse_rollback),
            patch.object(self.updater, "probe_runtime", side_effect=RuntimeError("cannot import library")),
        ):
            with self.assertRaisesRegex(RuntimeError, "Could not restore the previous packages"):
                self.updater.replace_packages(self.root, self.candidate, self.backup, "test token")

        self.assertTrue((self.backup.with_suffix("") / "original-package.txt").is_file())
        self.assertTrue(self.backup.is_file())


@unittest.skipUnless(os.name == "nt", "Windows batch launcher")
class WindowsStartTests(unittest.TestCase):
    def test_missing_runtime_reports_failure(self):
        with tempfile.TemporaryDirectory(prefix="studio missing ") as directory:
            root = Path(directory)
            shutil.copyfile(ROOT / "start.bat", root / "start.bat")
            result = subprocess.run(
                ["cmd", "/d", "/c", "call", str(root / "start.bat")],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("README.md", result.stderr)

    def test_source_launch_forwards_arguments_directory_and_exit_code(self):
        with tempfile.TemporaryDirectory(prefix="studio source ") as directory:
            root = Path(directory)
            shutil.copyfile(ROOT / "start.bat", root / "start.bat")
            venv.EnvBuilder(with_pip=False).create(root / ".venv")
            package = root / "api/app"
            package.mkdir(parents=True)
            (package / "launcher.py").write_text(
                "import json, os, sys\nprint(json.dumps({'args': sys.argv[1:], 'cwd': os.getcwd()}))\n"
                "raise SystemExit(7)\n", encoding="utf-8",
            )
            elsewhere = root / "elsewhere"
            elsewhere.mkdir()
            args = ["--port", "18791", "--no-browser", "--self-test", "--test-label", "value with spaces"]
            result = subprocess.run(
                ["cmd", "/d", "/c", "call", str(root / "start.bat"), *args], cwd=elsewhere,
                capture_output=True, text=True, encoding="utf-8", check=False,
            )
            self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
            launched = json.loads(result.stdout)
            self.assertEqual(launched["args"], args)
            self.assertEqual(Path(launched["cwd"]), root)


if __name__ == "__main__":
    unittest.main()
