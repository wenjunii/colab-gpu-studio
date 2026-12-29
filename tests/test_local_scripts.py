"""Focused setup and Windows launcher regressions; no app or GPU is started."""

import contextlib
import gzip
import hashlib
import importlib.util
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import unittest
import venv
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from cryptography.fernet import Fernet

from scripts import backup, offline_helpers

ROOT = Path(__file__).resolve().parents[1]


def read_env(path):
    return dict(line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines())


class SetupTests(unittest.TestCase):
    def test_pillow_uses_static_codecs_without_changing_vcpkg(self):
        with patch.dict(sys.modules, {"offline_helpers": offline_helpers}):
            from scripts import setup_source

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prefix = root / "installed/x64-windows-static-md"
        (prefix / "lib").mkdir(parents=True)
        (prefix / "include").mkdir()
        for name in ("lib/zs.lib", "include/zlib.h", "include/zconf.h", "lib/libsharpyuv.lib"):
            (prefix / name).write_bytes(name.encode())
        env = {"VCPKG_ROOT": str(root), "JPEG_ROOT": "custom", "_LINK_": "/nologo"}
        setup_source.configure_pillow(env, root / "scratch")
        self.assertEqual(env["JPEG_ROOT"], "custom")
        self.assertEqual(env["WEBP_ROOT"], str(prefix))
        self.assertEqual(env["_LINK_"], f'/nologo "{prefix / "lib/libsharpyuv.lib"}"')
        staged = Path(env["ZLIB_ROOT"])
        self.assertEqual((staged / "lib/z.lib").read_bytes(), b"lib/zs.lib")
        self.assertEqual((staged / "include/zconf.h").read_bytes(), b"include/zconf.h")
        self.assertFalse((prefix / "lib/z.lib").exists())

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


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="studio backup ")))
        self.data = self.root / "数据 #1"
        self.data.mkdir()
        self.database = self.data / "studio.db"
        self.output = self.root / "snapshots"

    def test_snapshot_contains_committed_wal_data_and_local_media(self):
        with contextlib.closing(sqlite3.connect(self.database)) as writer:
            self.assertEqual(writer.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
            writer.execute("CREATE TABLE example (value TEXT)")
            writer.execute("INSERT INTO example VALUES ('sample')")
            writer.commit()
            assets = self.data / "assets"
            assets.mkdir()
            (assets / "example.txt").write_text("local media", encoding="utf-8")
            (self.data / ".env").write_text("synthetic configuration", encoding="utf-8")
            archive, digest = backup.create_backup(self.database, self.data, self.output)

        self.assertEqual(list(self.output.iterdir()), [archive])
        self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(), digest)
        self.assertEqual(backup.verify_backup(archive, digest.upper()), (archive, digest, 1))
        recovered = self.root / "recovered backup"
        self.assertEqual(backup.verify_backup(archive, digest, restore_to=recovered), (archive, digest, 1))
        self.assertEqual((recovered / "assets/example.txt").read_text(encoding="utf-8"), "local media")
        self.assertFalse((recovered / ".env").exists())
        with tarfile.open(archive, "r:gz") as contents:
            self.assertEqual(contents.getnames(), ["studio.db", "assets", "assets/example.txt"])
        with contextlib.closing(sqlite3.connect(recovered / "studio.db")) as connection:
            self.assertEqual(connection.execute("SELECT value FROM example").fetchall(), [("sample",)])

    def test_recovery_keeps_an_existing_destination(self):
        with contextlib.closing(sqlite3.connect(self.database)):
            pass
        archive, digest = backup.create_backup(self.database, self.data, self.output)
        recovered = self.root / "recovered"
        recovered.mkdir()
        sentinel = recovered / "keep.txt"
        sentinel.write_bytes(b"original")
        with self.assertRaisesRegex(FileExistsError, "Choose a new recovery folder"):
            backup.verify_backup(archive, digest, restore_to=recovered)
        self.assertEqual(list(recovered.iterdir()), [sentinel])
        self.assertEqual(sentinel.read_bytes(), b"original")

    def test_recovery_rejects_unexpected_paths_and_links(self):
        with contextlib.closing(sqlite3.connect(self.database)) as connection:
            connection.execute("CREATE TABLE example (value TEXT)")
        cases = [
            ("assets/../outside.txt", tarfile.REGTYPE),
            ("assets/link", tarfile.SYMTYPE),
            ("metadata/link", tarfile.LNKTYPE),
        ]
        if os.name == "nt":
            cases.extend((("gpu/NUL.txt", tarfile.REGTYPE), ("gpu/file:stream", tarfile.REGTYPE)))
        archive = self.root / "extra-entry.tgz"
        recovered = self.root / "recovered"
        for name, entry_type in cases:
            with self.subTest(name=name, entry_type=entry_type):
                with tarfile.open(archive, "w:gz") as contents:
                    contents.add(self.database, arcname="studio.db")
                    entry = tarfile.TarInfo(name)
                    entry.type = entry_type
                    entry.linkname = "studio.db"
                    contents.addfile(entry)
                with self.assertRaises(ValueError):
                    backup.verify_backup(archive, restore_to=recovered)
                self.assertFalse(recovered.exists())
                self.assertEqual(list(self.root.glob(".gpu-studio-backup-*")), [])

    def test_verification_rejects_a_mismatched_checksum(self):
        with contextlib.closing(sqlite3.connect(self.database)):
            pass
        archive, _ = backup.create_backup(self.database, self.data, self.output)
        with self.assertRaisesRegex(ValueError, "does not match the expected SHA-256"):
            backup.verify_backup(archive, "0" * 64)

    def test_verification_checks_the_gzip_trailer(self):
        with contextlib.closing(sqlite3.connect(self.database)):
            pass
        archive, _ = backup.create_backup(self.database, self.data, self.output)
        payload = bytearray(archive.read_bytes())
        truncated = self.root / "truncated.tgz"
        truncated.write_bytes(payload[:-8])
        with self.assertRaises(EOFError):
            backup.verify_backup(truncated)
        payload[-8] ^= 1
        damaged = self.root / "damaged.tgz"
        damaged.write_bytes(payload)
        recovered = self.root / "recovered"
        with self.assertRaises(gzip.BadGzipFile):
            backup.verify_backup(damaged, restore_to=recovered)
        self.assertFalse(recovered.exists())
        self.assertEqual(list(self.root.glob(".gpu-studio-backup-*")), [])

    def test_verification_rejects_a_tar_without_end_markers(self):
        with contextlib.closing(sqlite3.connect(self.database)) as connection:
            connection.execute("CREATE TABLE example (value TEXT)")
        payload = io.BytesIO()
        with tarfile.open(fileobj=payload, mode="w") as contents:
            contents.add(self.database, arcname="studio.db")
            end_of_members = contents.offset
        truncated = self.root / "incomplete.tgz"
        truncated.write_bytes(gzip.compress(payload.getvalue()[:end_of_members]))
        with self.assertRaisesRegex(ValueError, "missing its tar end markers"):
            backup.verify_backup(truncated)

    def test_verification_rejects_a_non_sqlite_snapshot(self):
        self.database.write_bytes(b"not a SQLite database")
        archive = self.root / "invalid-snapshot.tgz"
        with tarfile.open(archive, "w:gz") as contents:
            contents.add(self.database, arcname="studio.db")
        with self.assertRaises(sqlite3.DatabaseError):
            backup.verify_backup(archive)

    def test_missing_database_is_not_created(self):
        with self.assertRaises(FileNotFoundError):
            backup.create_backup(self.database, self.data, self.output)
        self.assertFalse(self.database.exists())
        self.assertFalse(self.output.exists())

    def test_archive_write_failure_cleans_the_staged_files(self):
        with contextlib.closing(sqlite3.connect(self.database)):
            pass
        with patch.object(tarfile.TarFile, "add", side_effect=OSError("write failed")):
            with self.assertRaisesRegex(OSError, "write failed"):
                backup.create_backup(self.database, self.data, self.output)
        self.assertEqual(list(self.output.iterdir()), [])

    def test_backup_output_cannot_be_inside_archived_media(self):
        with contextlib.closing(sqlite3.connect(self.database)):
            pass
        output = self.data / "assets" / "backups"
        with self.assertRaisesRegex(ValueError, "outside the media folders"):
            backup.create_backup(self.database, self.data, output)
        self.assertFalse(output.exists())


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
        self.original = self.updater.package_manifest(self.packages)
        self.backup = self.save_backup()

    def save_backup(self):
        return self.updater.save_runtime_backup(
            self.root, self.root / "backups", self.candidate.parent, self.packages, self.original,
        )

    def test_runtime_backup_rejects_changed_contents_before_publishing(self):
        (self.packages / "original-package.txt").write_text("modified", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "backup contents differ"):
            self.save_backup()
        self.assertEqual(list(self.backup.parent.iterdir()), [self.backup])

    def test_runtime_backup_rejects_changed_file_list(self):
        (self.packages / "extra.txt").write_text("new", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "backup file list"):
            self.save_backup()
        self.assertEqual(list(self.backup.parent.iterdir()), [self.backup])

    def test_pillow_upgrade_requires_exact_copy_of_other_packages(self):
        versions = {"cryptography": "50.0.2", "pillow": "13.0.0"}
        original = self.root / "original"
        staged = self.root / "updated"
        for directory, version in ((original, "13.0.0"), (staged, "13.1.0.dev0")):
            for name in ("PIL", f"pillow-{version}.dist-info", "cryptography"):
                (directory / name).mkdir(parents=True)
                (directory / name / "file").write_text("keep" if name == "cryptography" else version)
        manifest = self.updater.package_manifest(original)
        self.updater.verify_preserved_packages(staged, manifest, versions)
        other = staged / "cryptography/file"
        for change in ("modified", "missing", "extra"):
            with self.subTest(change=change):
                if change == "modified":
                    other.write_text("edit")
                elif change == "missing":
                    other.unlink()
                else:
                    other.write_text("keep")
                    (staged / "extra.txt").write_text("new")
                with self.assertRaisesRegex(RuntimeError, "outside the selected packages"):
                    self.updater.verify_preserved_packages(staged, manifest, versions)

    def test_runtime_accepts_known_pillow_versions_and_rejects_other_builds(self):
        def install(name, version):
            entry = self.packages / f"{name}-{version}.dist-info"
            entry.mkdir()
            (entry / "METADATA").write_text(f"Name: {name}\nVersion: {version}\n", encoding="utf-8")
            return entry

        install("cryptography", "50.0.2")
        for version in ("11.3.0", "13.0.0", "13.1.0.dev0"):
            entry = install("pillow", version)
            self.assertEqual(self.updater.installed_versions(self.packages)["pillow"], version)
            shutil.rmtree(entry)
        install("pillow", "13.1.0")
        with self.assertRaisesRegex(ValueError, "pillow"):
            self.updater.installed_versions(self.packages)

    def test_changed_pillow_wheel_is_rejected_before_pip_runs(self):
        local = self.root / "unverified.whl"
        local.write_bytes(b"different build with the same version")
        versions = {"cryptography": "50.0.2", "pillow": "13.0.0"}
        with patch.object(subprocess, "run") as run, patch.object(self.updater, "urlopen") as download:
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                self.updater.build_candidate(self.candidate.parent, self.packages, versions, local)
        run.assert_not_called()
        download.assert_not_called()

    def test_pillow_archive_and_extracted_wheel_must_both_match(self):
        stage = self.candidate.parent
        archive = io.BytesIO()
        with ZipFile(archive, "w") as package:
            package.writestr("pillow.whl", b"build")

        def fetch(command, *, stdout, **kwargs):
            self.assertEqual(command[-1], self.updater.PILLOW_ARTIFACT)
            stdout.write(archive.getvalue())

        with (
            patch.object(shutil, "which", return_value="gh"),
            patch.object(subprocess, "run", side_effect=fetch),
            patch.object(self.updater, "PILLOW_ARCHIVE_SHA256", hashlib.sha256(archive.getvalue()).hexdigest()),
        ):
            with self.assertRaisesRegex(ValueError, "SHA-256 for pillow.whl"):
                self.updater.stage_pillow(stage / "pillow.whl", None)
            with self.assertRaisesRegex(ValueError, "SHA-256 for pillow-windows.zip"):
                with patch.object(self.updater, "PILLOW_ARCHIVE_SHA256", "0" * 64):
                    self.updater.stage_pillow(self.candidate / "pillow.whl", None)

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


class GitHubSyncTests(unittest.TestCase):
    def setUp(self):
        with patch.dict(sys.modules, {"offline_helpers": offline_helpers}):
            from scripts import sync_github

        self.sync = sync_github
        self.commands = []
        self.email = "123+tester@users.noreply.github.com"
        self.author = self.email
        self.head = "a" * 40
        self.merge = "b" * 40
        self.history = ""
        self.stale_main = False
        self.pull = {
            "base": {"ref": "main"},
            "head": {"sha": self.head},
            "state": "open",
            "draft": False,
            "merged": False,
            "merge_commit_sha": self.merge,
        }
        self.enterContext(patch.object(self.sync, "output", side_effect=self.command))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def command(self, *args):
        self.commands.append(args)
        if args[:4] == ("git", "remote", "get-url", "--all"):
            return f"https://github.com/{self.sync.REPO}.git"
        if args == ("git", "config", "--get", "user.email"):
            return self.email
        if args == ("git", "rev-parse", "HEAD"):
            return self.head
        if args[:2] == ("git", "log"):
            return self.history
        if args[:2] == ("gh", "api"):
            return json.dumps(self.pull)
        if args[:3] == ("gh", "pr", "merge"):
            self.pull.update(state="closed", merged=True)
        if args[:2] == ("git", "show"):
            return f"{self.author}\nnoreply@github.com"
        if self.stale_main and args == ("git", "merge-base", "--is-ancestor", self.sync.MAIN, self.sync.ORIGIN_MAIN):
            raise subprocess.CalledProcessError(1, args)
        return ""

    def test_check_reviews_outgoing_history_without_pushing_or_merging(self):
        self.history = f"aaaaaaa\0{self.email}\0{self.email}\nbbbbbbb\0{self.email}\0noreply@github.com"
        with patch.object(sys, "argv", ["sync_github.py", "--check"]):
            self.sync.main()
        self.assertIn("2 total", self.output.getvalue())
        self.assertIn((
            "git", "log", "--no-show-signature", "--format=%h%x00%ae%x00%ce", f"{self.sync.ORIGIN_MAIN}..{self.head}",
        ), self.commands)
        self.assertTrue(all(cmd[0] == "git" for cmd in self.commands))
        self.assertFalse(any(cmd[1] in {"push", "merge", "switch"} for cmd in self.commands))

    def test_check_flags_earlier_author_and_committer_without_printing_private_email(self):
        private = "personal@example.com"
        for role, author, committer in (("author", private, self.email), ("committer", self.email, private)):
            with self.subTest(role=role):
                self.history = f"aaaaaaa\0{self.email}\0{self.email}\nbbbbbbb\0{author}\0{committer}"
                with self.assertRaisesRegex(ValueError, f"bbbbbbb.*{role}") as result:
                    self.sync.check_outgoing()
                self.assertNotIn(private, str(result.exception) + self.output.getvalue())

    def test_check_handles_up_to_date_branch(self):
        self.sync.check_outgoing()
        self.assertIn("No outgoing commits", self.output.getvalue())

    def test_passes_noreply_and_the_tested_head_to_github(self):
        self.sync.sync(2)
        self.assertIn((
            "gh", "pr", "merge", "2", "--repo", f"github.com/{self.sync.REPO}", "--merge",
            "--author-email", self.email, "--match-head-commit", self.head,
        ), self.commands)
        self.assertIn(("git", "merge", "--ff-only", self.sync.ORIGIN_MAIN), self.commands)

    def test_merge_rechecks_outgoing_history_and_hides_private_address(self):
        private = "personal@example.com"
        self.history = f"aaaaaaa\0{self.email}\0{self.email}\nbbbbbbb\0{private}\0{self.email}"
        with self.assertRaisesRegex(ValueError, "bbbbbbb.*author") as error:
            self.sync.sync(2)
        self.assertNotIn(private, str(error.exception) + self.output.getvalue())
        self.assertFalse(any(cmd[:3] == ("gh", "pr", "merge") for cmd in self.commands))
        self.assertFalse(any(cmd[:2] == ("git", "switch") for cmd in self.commands))

    def test_changed_head_stops_before_merge(self):
        self.head = "c" * 40
        with self.assertRaisesRegex(ValueError, "differs from the pull request head"):
            self.sync.sync(2)
        self.assertFalse(any(args[:3] == ("gh", "pr", "merge") for args in self.commands))

    def test_merged_pull_request_can_resume_local_sync(self):
        self.pull.update(state="closed", merged=True)
        self.head = "c" * 40
        self.sync.sync(2)
        self.assertFalse(any(args[:3] == ("gh", "pr", "merge") for args in self.commands))
        self.assertIn(("git", "merge", "--ff-only", self.sync.ORIGIN_MAIN), self.commands)

    def test_unexpected_merge_author_stops_before_switching_branches(self):
        self.author = "tester@example.com"
        with self.assertRaisesRegex(ValueError, "expected noreply identity"):
            self.sync.sync(2)
        self.assertNotIn(("git", "switch", "main"), self.commands)

    def test_old_local_main_stops_before_merge(self):
        self.stale_main = True
        with self.assertRaisesRegex(ValueError, "Local main has commits outside origin/main"):
            self.sync.sync(2)
        self.assertFalse(any(args[:3] == ("gh", "pr", "merge") for args in self.commands))


@unittest.skipUnless(os.name == "nt", "Windows batch launcher")
class WindowsBackupLauncherTests(unittest.TestCase):
    def test_backup_launches_with_the_selected_runtime_and_forwards_arguments(self):
        for standalone in (False, True):
            with (
                self.subTest(standalone=standalone),
                tempfile.TemporaryDirectory(prefix="studio backup ") as directory,
            ):
                root = Path(directory)
                shutil.copyfile(ROOT / "backup.bat", root / "backup.bat")
                runtime = root / ("runtime" if standalone else ".venv")
                venv.EnvBuilder(with_pip=False).create(runtime)
                executable = runtime / "Scripts/python.exe"
                imports = [root / "api"]
                if standalone:
                    bundled = runtime / "python/python.exe"
                    bundled.parent.mkdir()
                    shutil.copyfile(executable, bundled)
                    executable = bundled
                    imports.append(runtime / "site-packages")
                    unused = root / ".venv/Scripts/python.exe"
                    unused.parent.mkdir(parents=True)
                    unused.touch()

                scripts = root / "scripts"
                scripts.mkdir()
                (scripts / "backup.py").write_text(
                    "import json, os, sys\n"
                    "print(json.dumps({'args': sys.argv[1:], 'cwd': os.getcwd(), "
                    "'python': sys.executable, 'pythonpath': os.environ['PYTHONPATH']}))\n"
                    "raise SystemExit(7)\n",
                    encoding="utf-8",
                )
                elsewhere = root / "other directory"
                elsewhere.mkdir()
                args = ["--output", "backup archives"]
                result = subprocess.run(
                    ["cmd", "/d", "/c", "call", str(root / "backup.bat"), *args],
                    cwd=elsewhere, capture_output=True, text=True, encoding="utf-8", check=False,
                )
                self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
                launched = json.loads(result.stdout)
                self.assertEqual(launched["args"], args)
                self.assertEqual(Path(launched["cwd"]), root)
                self.assertEqual(Path(launched["python"]), executable)
                self.assertEqual([Path(path) for path in launched["pythonpath"].split(os.pathsep)], imports)


@unittest.skipUnless(os.name == "nt", "Windows standalone updater")
class WindowsStandaloneUpdateTests(unittest.TestCase):
    def setUp(self):
        with patch.dict(sys.modules, {"offline_helpers": offline_helpers}):
            from scripts import update_standalone

        self.updater = update_standalone
        self.workspace = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="studio standalone update ")))
        self.root = self.workspace / "standalone"
        self.root.mkdir()
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def test_compatibility_uses_original_package_lock_after_dashboard_changes(self):
        updater = self.updater
        header = f"Colab GPU Studio {updater.VERSION} standalone build\n"
        (self.root / "BUILD_INFO.txt").write_text(header, encoding="utf-8")
        for name in ("Colab-GPU-Studio.exe", "runtime/python/python.exe", updater.WEB_INDEX, *updater.BACKEND_FILES):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()

        def git_read(command, path):
            self.assertEqual(command, "show")
            if path.endswith(":pyproject.toml"):
                return f'[project]\nversion = "{updater.VERSION}"\n'.encode()
            return b"original\n" if path == f"{updater.PACKAGE_REVISION}:requirements.lock" else b"newer\n"

        lock = self.root / "requirements.lock"
        with patch.object(updater, "git_read", side_effect=git_read):
            lock.write_bytes(b"original\r\n")
            updater.check_installation(self.root)
            lock.write_bytes(b"newer\n")
            with self.assertRaisesRegex(ValueError, "original package lock"):
                updater.check_installation(self.root)

    def create_dashboard(self):
        files = {
            self.updater.WEB_INDEX: (
                b'<script type="module" src="/assets/index-active.js"></script>'
                b'<link rel="stylesheet" href="/assets/index-active.css">'
            ),
            "web/dist/assets/index-active.js": (
                b"/api/gpu/compute/credits? daily_estimated_units monthly_estimated_units cu-planner"
            ),
            "web/dist/assets/index-active.css": b"body {}",
            "api/app/compute_routes.py": b'@router.get("/compute/credits")',
            "api/app/main.py": b"daily_estimated_units monthly_estimated_units",
        }
        for name, contents in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents)
        return files

    def test_dashboard_check_reports_features_without_building_or_writing(self):
        files = self.create_dashboard()
        with (
            patch.object(sys, "argv", ["update_standalone.py", "--check", "--install-dir", str(self.root)]),
            patch.object(self.updater, "check_installation"),
            patch.object(self.updater, "studio_running", return_value=True),
            patch.object(self.updater, "build_update") as build,
        ):
            self.updater.main()
            build.assert_not_called()
        self.assertIn("Detected the Colab balance check, rolling CU estimates and CU calculator", self.output.getvalue())
        self.assertEqual({p.relative_to(self.root).as_posix(): p.read_bytes()
                          for p in self.root.rglob("*") if p.is_file()}, files)

    def test_dashboard_check_ignores_unused_bundles_and_requires_both_api_features(self):
        files = self.create_dashboard()
        script = "web/dist/assets/index-active.js"
        (self.root / "web/dist/assets/index-unused.js").write_bytes(files[script])
        for name, content, expected in (
            (script, files[script].replace(b"cu-planner", b""), "CU calculator"),
            (script, b"/api/gpu/compute/credits? monthly_estimated_units", "rolling CU estimates"),
            ("api/app/main.py", b"daily_estimated_units", "rolling CU estimates"),
            ("api/app/compute_routes.py", b"", "Colab balance check"),
            ("web/dist/assets/index-active.css", b"", "Missing or empty"),
        ):
            with self.subTest(name=name):
                (self.root / name).write_bytes(content)
                with self.assertRaisesRegex(self.updater.DashboardUpdateNeeded, expected):
                    self.updater.dashboard_files(self.root)
                (self.root / name).write_bytes(files[name])

    def test_verify_dashboard_runs_an_isolated_check_without_updating(self):
        files = self.create_dashboard()
        script = "web/dist/assets/index-active.js"
        (self.root / script).write_bytes(files[script].replace(b"cu-planner", b""))
        private = {"STUDIO_PASSWORD": "private", "DATABASE_URL": "private", "GOOGLE_APPLICATION_CREDENTIALS": "private"}
        with (
            patch.dict(os.environ, private),
            patch.object(sys, "argv", ["update_standalone.py", "--verify-dashboard", "--install-dir", str(self.root)]),
            patch.object(self.updater, "check_installation"),
            patch.object(self.updater, "build_update") as build,
            patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "DASHBOARD_OK\n", "")) as run,
        ):
            self.updater.main()
        build.assert_not_called()
        run.assert_called_once()
        command = run.call_args.args[0]
        options = run.call_args.kwargs
        self.assertEqual(Path(command[0]), self.root / "runtime/python/python.exe")
        self.assertIn("-I", command)
        self.assertIn("-B", command)
        self.assertTrue(private.keys().isdisjoint(options["env"]))
        self.assertEqual(options["env"]["STUDIO_OFFLINE_TEST"], "1")
        self.assertEqual(options["env"]["GPU_REAL_ENABLED"], "0")
        self.assertFalse(Path(options["cwd"]).exists())
        self.assertFalse((self.root / "backups").exists())

    def test_calculator_check_uses_only_active_web_files_and_the_callers_python(self):
        files = self.create_dashboard()
        (self.root / "web/dist/assets/index-old.js").write_bytes(b"old bundle")
        (self.root / ".env").write_bytes(b"private settings")
        private = {"STUDIO_PASSWORD": "private", "GOOGLE_APPLICATION_CREDENTIALS": "private",
                   "DATABASE_URL": "private", "OFFLINE_BROWSER_BASE": "http://127.0.0.1:8788"}
        browser = str(self.workspace / "custom chrome.exe")
        with (
            patch.dict(os.environ, {**private, "OFFLINE_CHROMIUM": browser, "GPU_REAL_ENABLED": "1"}),
            patch.object(sys, "argv", ["update_standalone.py", "--verify-calculator", "--install-dir", str(self.root)]),
            patch.object(self.updater, "check_installation"),
            patch.object(self.updater, "build_update") as build,
            patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run,
        ):
            self.updater.main()
        build.assert_not_called()
        run.assert_called_once()
        command = run.call_args.args[0]
        self.assertEqual(command[0], sys.executable)
        self.assertIn(str(ROOT / "scripts/offline_compute_browser_check.py"), command)
        self.assertCountEqual(command[command.index("--installed") + 1:],
                              [str(self.root / name) for name in files if name.startswith("web/dist/")])
        options = run.call_args.kwargs
        self.assertTrue(private.keys().isdisjoint(options["env"]))
        self.assertEqual(options["env"]["GPU_REAL_ENABLED"], "0")
        self.assertEqual(options["env"]["OFFLINE_CHROMIUM"], browser)
        self.assertFalse(Path(options["cwd"]).exists())
        self.assertFalse((self.root / "backups").exists())

    def test_calculator_check_propagates_browser_failure_and_rejects_older_dashboards(self):
        files = self.create_dashboard()
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1)) as run:
            with self.assertRaisesRegex(RuntimeError, "calculator check failed"):
                self.updater.verify_calculator(self.root)
            self.assertFalse(Path(run.call_args.kwargs["cwd"]).exists())
            script = "web/dist/assets/index-active.js"
            (self.root / script).write_bytes(files[script].replace(b"cu-planner", b""))
            with self.assertRaisesRegex(self.updater.DashboardUpdateNeeded, "CU calculator"):
                self.updater.verify_calculator(self.root)
            run.assert_called_once()

    def test_calculator_check_cannot_be_combined_with_other_modes(self):
        for other in ("--check", "--verify-dashboard", "--backup-tools"):
            with (
                self.subTest(other=other),
                patch.object(sys, "argv", ["update_standalone.py", "--verify-calculator", other]),
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as error,
            ):
                self.updater.main()
            self.assertEqual(error.exception.code, 2)

    def test_failed_dashboard_verification_restores_old_page_and_removes_new_assets(self):
        previous = self.create_dashboard()
        index = self.updater.WEB_INDEX
        script = "web/dist/assets/index-active.js"
        new_script = "web/dist/assets/index-new.js"
        stage = self.workspace / "stage"
        (stage / "web/dist/assets").mkdir(parents=True)
        (stage / index).write_bytes(previous[index].replace(b"index-active.js", b"index-new.js"))
        (stage / new_script).write_bytes(previous[script])
        with (
            patch.object(self.updater, "studio_running", return_value=False),
            patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "", "bad CU totals")) as run,
            self.assertRaisesRegex(RuntimeError, "bad CU totals.*Previous files were restored"),
        ):
            self.updater.apply_update(self.root, stage, [new_script, index])
        self.assertIn(new_script, run.call_args.args[0])
        self.assertFalse((self.root / new_script).exists())
        self.assertEqual({name: (self.root / name).read_bytes() for name in previous}, previous)
        archive, = (self.root / "backups").glob("standalone-code-*.zip")
        with ZipFile(archive) as backup_zip:
            self.assertEqual(backup_zip.read(index), previous[index])

    def test_bad_rollback_archive_stops_before_replacing_files(self):
        backups = self.root / "backups"
        backups.mkdir()
        launcher = self.root / "backup.bat"
        launcher.write_bytes(b"old launcher")
        with (
            patch.object(ZipFile, "read", return_value=b"wrong launcher"),
            patch.object(self.updater, "replace_file") as replace,
            self.assertRaisesRegex(RuntimeError, "rollback archive differs"),
        ):
            self.updater.replace_update(self.root, ROOT, ["backup.bat"], backups)
        replace.assert_not_called()
        self.assertEqual(launcher.read_bytes(), b"old launcher")
        self.assertEqual(list(backups.iterdir()), [])

    def create_bundled_python(self):
        runtime = self.root / "runtime"
        venv.EnvBuilder(with_pip=False).create(runtime)
        bundled = runtime / "python/python.exe"
        bundled.parent.mkdir()
        shutil.copyfile(runtime / "Scripts/python.exe", bundled)

    def test_updater_installs_recovery_and_keeps_settings_and_data(self):
        self.create_bundled_python()
        launcher = self.root / "backup.bat"
        previous = b"@echo previous launcher\r\n"
        launcher.write_bytes(previous)
        config = self.root / ".env"
        config.write_bytes(b"STUDIO_PASSWORD=test-settings\r\n")
        data = self.root / "data"
        data.mkdir()
        database = data / "studio.db"
        with contextlib.closing(sqlite3.connect(database)) as connection:
            connection.execute("CREATE TABLE example (value TEXT)")
        archive, digest = backup.create_backup(database, data, self.workspace / "sample backups")
        protected = {path: path.read_bytes() for path in (config, database, archive)}

        self.updater.update_backup_tools(self.root, check=True)
        self.assertIn("scripts/backup.py, backup.bat", self.output.getvalue())
        self.assertEqual(launcher.read_bytes(), previous)
        self.assertFalse((self.root / "scripts").exists())
        self.assertFalse((self.root / "backups").exists())

        self.updater.update_backup_tools(self.root, check=False)
        for name in self.updater.BACKUP_FILES:
            self.assertEqual((self.root / name).read_bytes(), (ROOT / name).read_bytes())
        archive_paths = list((self.root / "backups").glob("standalone-code-*.zip"))
        self.assertEqual(len(archive_paths), 1)
        with ZipFile(archive_paths[0]) as rollback:
            self.assertEqual(rollback.namelist(), ["backup.bat"])
            self.assertEqual(rollback.read("backup.bat"), previous)

        recovered = self.workspace / "recovered backup"
        result = subprocess.run(
            ["cmd", "/d", "/c", "call", str(launcher), "--verify", str(archive), "--sha256", digest,
             "--restore-to", str(recovered)],
            cwd=self.workspace, capture_output=True, encoding="utf-8", check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["database"], "ok")
        self.assertEqual(Path(report["restored_to"]), recovered)
        self.assertTrue((recovered / "studio.db").is_file())

        self.updater.update_backup_tools(self.root, check=False)
        self.assertIn("The installed backup tools are already current.", self.output.getvalue())
        self.assertEqual(list((self.root / "backups").glob("standalone-code-*.zip")), archive_paths)
        self.assertEqual({path: path.read_bytes() for path in protected}, protected)

    def test_updater_rejects_a_candidate_that_does_not_recover_the_sample(self):
        self.create_bundled_python()
        source = self.workspace / "incomplete update"
        candidate = source / "scripts/backup.py"
        candidate.parent.mkdir(parents=True)
        candidate.write_text('print("--verify ARCHIVE --sha256 HASH --restore-to DIRECTORY")\n', encoding="utf-8")
        (source / "backup.bat").write_bytes(b"replacement launcher")

        launcher = self.root / "backup.bat"
        launcher.write_bytes(b"previous launcher")
        script = self.root / "scripts/backup.py"
        script.parent.mkdir()
        script.write_bytes(b"previous script")

        with patch.object(self.updater, "ROOT", source):
            with self.assertRaisesRegex(ValueError, "did not recover the sample database and media"):
                self.updater.update_backup_tools(self.root, check=False)

        self.assertEqual(launcher.read_bytes(), b"previous launcher")
        self.assertEqual(script.read_bytes(), b"previous script")
        self.assertFalse((self.root / "backups").exists())

    def test_partial_update_restores_old_script_and_removes_new_launcher(self):
        script = self.root / "scripts/backup.py"
        script.parent.mkdir()
        script.write_bytes(b"previous script")
        backups = self.root / "backups"
        backups.mkdir()
        replace_file = self.updater.replace_file

        def interrupt_launcher(path, contents):
            replace_file(path, contents)
            if path.name == "backup.bat":
                raise OSError("interrupted after writing the launcher")

        with patch.object(self.updater, "replace_file", side_effect=interrupt_launcher):
            with self.assertRaisesRegex(RuntimeError, "Previous files were restored."):
                self.updater.replace_update(self.root, ROOT, self.updater.BACKUP_FILES, backups)

        self.assertEqual(script.read_bytes(), b"previous script")
        self.assertFalse((self.root / "backup.bat").exists())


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
