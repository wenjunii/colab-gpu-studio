"""Child process for update_standalone.py --verify-dashboard, run by the bundled Python."""

import os
import secrets
import sys
import time
from pathlib import Path


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def check_usage(client, repo):
    def usage():
        reply = client.get("/api/gpu/usage")
        reply.raise_for_status()
        return reply.json()["data"]

    initial = usage()
    require(initial["daily_estimated_units"] is None and initial["monthly_estimated_units"] is None,
            "A missing CU rate should leave both estimates unavailable.")

    os.environ["GPU_UNIT_RATE"] = "1"
    now = time.time()
    for age, units in ((3600, 3.25), (2 * 86400, 9), (32 * 86400, 40)):
        repo.create("usage", "owner", {"created_epoch": now - age, "units_estimate": units})
    repo.create("usage", "owner", {"created_epoch": now, "units_estimate": 100, "simulated": True})
    repo.create("usage", "other", {"created_epoch": now, "units_estimate": 100})
    totals = usage()
    require(totals["daily_estimated_units"] == 3.25 and totals["monthly_estimated_units"] == 12.25,
            "The CU totals do not match the two rolling windows.")

    repo.create("usage", "owner", {"created_epoch": now, "units_estimate": 0.75})
    refreshed = usage()
    require(refreshed["daily_estimated_units"] == 4 and refreshed["monthly_estimated_units"] == 13,
            "The CU totals did not refresh after another usage record.")


def main():
    root, packages, *pages = sys.argv[1:]
    root = Path(root)
    require(os.environ.get("STUDIO_OFFLINE_TEST") == "1" and Path.cwd() != root,
            "Run this check through update_standalone.py --verify-dashboard.")
    sys.path[:0] = [str(root / "api"), packages]
    from cryptography.fernet import Fernet

    os.environ.update(
        ENVIRONMENT="offline-test", DATABASE_URL="sqlite:///:memory:", DATA_DIR=str(Path.cwd() / "data"),
        GPU_UNIT_RATE="", STUDIO_PASSWORD=secrets.token_urlsafe(24), ENCRYPTION_KEY=Fernet.generate_key().decode(),
        SESSION_SECRET=secrets.token_urlsafe(48), SITE_URL="http://127.0.0.1",
    )
    from app import offline

    offline.install()
    from app.main import app, settings
    from fastapi.testclient import TestClient

    require(settings.database_url == "sqlite:///:memory:" and settings.data_dir == Path.cwd() / "data",
            "The offline test requires an isolated database and data directory.")
    with TestClient(app, base_url=settings.site_url) as client:
        client.get("/api/health").raise_for_status()
        for name in pages:
            url = "/" if name == "web/dist/index.html" else name.removeprefix("web/dist")
            response = client.get(url)
            response.raise_for_status()
            require(response.content == (root / name).read_bytes(), f"Unexpected content served for {url}.")
        client.post("/api/auth/login", json={"password": settings.studio_password}).raise_for_status()
        check_usage(client, app.state.repo)
    require(not offline.ATTEMPTS and not any(offline.COUNTS.values()), "Unexpected external activity.")
    print("DASHBOARD_OK")


if __name__ == "__main__":
    main()
