"""Create a verified backup of the SQLite database and local media."""

import argparse
import hashlib
import json
import os
import sqlite3
import tarfile
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

MEDIA_DIRS = ("assets", "gpu", "gpu-results", "metadata")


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
            if target.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise sqlite3.DatabaseError("SQLite snapshot failed its integrity check.")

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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="backups")
    args = parser.parse_args()
    from app.config import settings

    if not settings.database_url.startswith("sqlite:///"):
        raise SystemExit("PostgreSQL请先使用pg_dump -Fc；不要把运行中的数据库目录直接打包。")
    database = settings.database_url.removeprefix("sqlite:///")
    if not database or database == ":memory:":
        raise SystemExit("Backup requires a file-backed SQLite database.")
    try:
        destination, digest = create_backup(Path(database), settings.data_dir, Path(args.output))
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
