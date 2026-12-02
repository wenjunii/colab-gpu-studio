"""Create or verify a backup of the SQLite database and local media."""

import argparse
import gzip
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tarfile
import tempfile
import zlib
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

MEDIA_DIRS = ("assets", "gpu", "gpu-results", "metadata")


def check_snapshot(connection: sqlite3.Connection) -> None:
    if connection.execute("PRAGMA integrity_check").fetchone() != ("ok",):
        raise sqlite3.DatabaseError("SQLite snapshot failed its integrity check.")


def create_backup(database: Path, data_dir: Path, output: Path) -> tuple[Path, str]:
    database = database.resolve()
    if not database.is_file():
        raise FileNotFoundError(f"SQLite database file not found: {database}")

    output = output.resolve()
    media = [data_dir / name for name in MEDIA_DIRS]
    if any(output.is_relative_to(child.resolve()) for child in media):
        raise ValueError("Choose a backup destination outside the media folders.")
    output.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = output / f"gpu-studio-{stamp}-{uuid4().hex}.tgz"

    with tempfile.TemporaryDirectory(prefix=".gpu-studio-backup-", dir=output) as directory:
        stage = Path(directory)
        snapshot = stage / "studio.db"
        source_uri = f"{database.as_uri()}?mode=ro"
        with closing(sqlite3.connect(source_uri, uri=True)) as source, closing(sqlite3.connect(snapshot)) as target:
            source.backup(target)
            check_snapshot(target)

        staged_archive = stage / "backup.tgz"
        fd = os.open(staged_archive, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as raw, tarfile.open(fileobj=raw, mode="w:gz") as archive:
            archive.add(snapshot, arcname="studio.db")
            for child in media:
                if child.is_dir():
                    archive.add(child, arcname=child.name)
        with staged_archive.open("rb") as raw:
            digest = hashlib.file_digest(raw, "sha256").hexdigest()
        staged_archive.replace(destination)

    return destination, digest


def verify_backup(archive: Path, expected_sha256: str | None = None) -> tuple[Path, str, int]:
    if expected_sha256 is not None and not re.fullmatch("[0-9a-fA-F]{64}", expected_sha256):
        raise ValueError("The expected SHA-256 must contain 64 hexadecimal digits.")

    archive = archive.resolve(strict=True)
    media_files = 0
    with archive.open("rb") as raw:
        digest = hashlib.file_digest(raw, "sha256").hexdigest()
        if expected_sha256 is not None and digest != expected_sha256.lower():
            raise ValueError("The archive does not match the expected SHA-256.")
        raw.seek(0)

        with tempfile.TemporaryDirectory(prefix="studio-backup-verify-") as directory:
            snapshot = Path(directory) / "studio.db"
            with gzip.GzipFile(fileobj=raw, mode="rb") as compressed:
                with tarfile.open(fileobj=compressed, mode="r:") as contents:
                    for member in contents:
                        if member.name == snapshot.name:
                            if snapshot.exists() or not member.isfile() or not member.size:
                                raise ValueError("The archive must contain one nonempty studio.db file.")
                            with contents.extractfile(member) as source, snapshot.open("xb") as target:
                                shutil.copyfileobj(source, target)
                        elif member.isfile():
                            media_files += 1
                # The tar iterator stops at the first zero block. Check the second before draining gzip.
                if compressed.read(tarfile.BLOCKSIZE) != bytes(tarfile.BLOCKSIZE):
                    raise ValueError("The archive is missing its tar end markers.")
                # Read to EOF to validate the gzip trailer.
                while compressed.read(1024 * 1024):
                    pass
            if not snapshot.is_file():
                raise ValueError("The archive does not contain studio.db.")
            with closing(sqlite3.connect(f"{snapshot.as_uri()}?mode=ro&immutable=1", uri=True)) as connection:
                check_snapshot(connection)
    return archive, digest, media_files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--output", type=Path, default=Path("backups"), help="Directory for new backups.")
    mode.add_argument("--verify", type=Path, metavar="ARCHIVE", help="Check a saved backup archive.")
    parser.add_argument("--sha256", metavar="HASH", help="Expected checksum for --verify.")
    args = parser.parse_args()
    if args.sha256 is not None and args.verify is None:
        parser.error("Use --sha256 with --verify.")
    if args.verify is not None:
        try:
            archive, digest, media_files = verify_backup(args.verify, args.sha256)
        except (OSError, ValueError, sqlite3.Error, tarfile.TarError, EOFError, zlib.error) as exc:
            raise SystemExit(f"Verification failed. {exc}") from exc
        print(json.dumps(
            {"path": str(archive), "sha256": digest, "database": "ok", "media_files": media_files},
            ensure_ascii=False,
        ))
        return

    from app.config import settings

    if not settings.database_url.startswith("sqlite:///"):
        raise SystemExit("PostgreSQL请先使用pg_dump -Fc；不要把运行中的数据库目录直接打包。")
    database = settings.database_url.removeprefix("sqlite:///")
    if not database or database == ":memory:":
        raise SystemExit("Backup requires a file-backed SQLite database.")
    try:
        destination, digest = create_backup(Path(database), settings.data_dir, args.output)
    except (OSError, ValueError, sqlite3.Error, tarfile.TarError) as exc:
        raise SystemExit(f"Backup stopped. {exc}") from exc
    print(
        json.dumps(
            {
                "path": str(destination),
                "sha256": digest,
                "notice": "归档包含加密凭据。请另行保管包含主密钥的 .env。",
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
