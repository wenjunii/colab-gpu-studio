import time

import httpx
import pytest
from app import compute_routes
from app.config import settings
from app.db import Store
from app.gpu.colab import GoogleColabProvider
from app.gpu.repository import Repository
from app.main import app
from app.security import encrypt_secret
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

URL = "/api/gpu/compute/credits"


@pytest.fixture
def credits_client(tmp_path, monkeypatch):
    store = Store("sqlite:///" + str(tmp_path / "credits.db"))
    monkeypatch.setattr(app.state, "store", store, raising=False)
    monkeypatch.setattr(settings, "studio_api_token", "test-credits-token")
    monkeypatch.setattr(settings, "encryption_key", Fernet.generate_key().decode())
    repo = Repository(store)
    for account, owner, enabled in (
        ("web-account", "owner", True),
        ("cli-account", "owner", True),
        ("disabled", "owner", False),
        ("unconnected", "owner", True),
        ("foreign", "other-owner", True),
    ):
        repo.create("accounts", owner, {
            "account_id": account, "enabled": enabled, "allow_allocation": False,
        }, record_id=account)
    for account, client_id in (
        ("web-account", "studio-web-client"),
        ("cli-account", "764086051850-test.apps.googleusercontent.com"),
    ):
        repo.create("credentials", "owner", {
            "account_id": account,
            "purpose": "colab",
            "provider": "google",
            "client_id": client_id,
            "encrypted_access_token": encrypt_secret(f"synthetic-access-{account}"),
            "encrypted_refresh_token": encrypt_secret("synthetic-refresh"),
            "expires_at": time.time() + 3600,
            "scope": "https://www.googleapis.com/auth/colaboratory",
        })
    with TestClient(app, headers={"Authorization": "Bearer test-credits-token"}) as client:
        yield client
    store.engine.dispose()


@pytest.mark.parametrize(("account", "path", "payload", "balance", "plan"), [
    ("web-account", "/v1beta/subscription", {"tier": "SUBSCRIPTION_TIER_PRO"}, None, "Pro"),
    ("web-account", "/v1beta/subscription", {"paidComputeUnitsBalance": "0"}, 0, None),
    ("web-account", "/v1beta/subscription", {"paidComputeUnitsBalance": "15.25"}, 15.25, None),
    ("cli-account", "/tun/m/ccu-info", {"currentBalance": 20}, 20, None),
    ("cli-account", "/tun/m/ccu-info", {}, None, None),
])
def test_credits_reads_only_the_selected_subscription(
    credits_client, monkeypatch, account, path, payload, balance, plan,
):
    calls = []

    def respond(request):
        calls.append((request.method, request.url.path))
        assert request.headers["Authorization"] == f"Bearer synthetic-access-{account}"
        return httpx.Response(200, json={**payload, "private_field": "never returned to Studio"})

    with httpx.Client(transport=httpx.MockTransport(respond)) as google:
        monkeypatch.setattr(
            compute_routes, "GoogleColabProvider",
            lambda repo, owner, account_id: GoogleColabProvider(
                repo, owner, account_id=account_id, client=google,
            ),
        )
        response = credits_client.get(URL, params={"account_id": account})

    assert response.status_code == 200, response.text
    assert "no-store" in response.headers["Cache-Control"]
    data = response.json()["data"]
    assert data == {"balance": balance, "plan": plan, "checked_at": data["checked_at"]}
    assert data["checked_at"] > 0
    assert calls == [("GET", path)]


def test_credits_rejects_unavailable_accounts_and_offline_mode(credits_client, monkeypatch):
    assert credits_client.get(URL).status_code == 422
    assert credits_client.get(URL, params={"account_id": "foreign"}).status_code == 404
    assert credits_client.get(URL, params={"account_id": "disabled"}).status_code == 409
    unconnected = credits_client.get(URL, params={"account_id": "unconnected"})
    assert unconnected.json()["error"]["code"] == "COLAB_REAUTH_REQUIRED"
    monkeypatch.setenv("STUDIO_OFFLINE_TEST", "1")
    offline = credits_client.get(URL, params={"account_id": "web-account"})
    assert offline.status_code == 409
    assert offline.json()["error"]["code"] == "OFFLINE_MODE"
