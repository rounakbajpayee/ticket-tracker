"""Authentication, encrypted session store, PKCE, and OAuth redirect protection tests."""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from ticket_tracker.auth import (
    AuthError,
    EncryptedSessionStore,
    GiteaOAuthProvider,
    sanitize_next_path,
)
from ticket_tracker.config import RuntimeSecrets, load_app_config
from ticket_tracker.gitea_client import GiteaClient
from ticket_tracker.server import create_app


def test_encrypted_session_store_encrypts_at_rest_and_enforces_single_use_state(tmp_path: Path) -> None:
    """EncryptedSessionStore encrypts OAuth tokens at rest and enforces single-use OAuth states."""
    db_path = tmp_path / "sessions.db"
    fernet_key = Fernet.generate_key().decode("ascii")
    store = EncryptedSessionStore(db_path, fernet_key)

    state = store.create_oauth_state(
        code_verifier="secret-verifier-123",
        redirect_uri="https://tickets.example/auth/callback",
    )
    verifier, redirect, next_path = store.consume_oauth_state(state)
    assert verifier == "secret-verifier-123"
    assert redirect == "https://tickets.example/auth/callback"
    assert next_path == "/"
    with pytest.raises(AuthError):
        store.consume_oauth_state(state)

    rec = store.create_session(
        provider="gitea",
        user_login="rounak",
        user_name="Rounak Bajpayee",
        avatar_url="",
        access_token="gitea-access-secret-xyz",
        refresh_token="gitea-refresh-secret-abc",
        token_expires_at=int(time.time()) + 3600,
    )

    raw_bytes = db_path.read_bytes()
    assert b"gitea-access-secret-xyz" not in raw_bytes
    assert b"gitea-refresh-secret-abc" not in raw_bytes

    loaded = store.get_session(rec.session_id)
    assert loaded is not None
    assert loaded.user_login == "rounak"
    assert loaded.access_token == "gitea-access-secret-xyz"
    assert loaded.refresh_token == "gitea-refresh-secret-abc"


def test_oauth_mandatory_flow_refresh_and_logout(
    tmp_path: Path,
    make_test_config: Callable[..., Path],
    make_oauth_provider: Callable[..., GiteaOAuthProvider],
) -> None:
    """Mandatory OAuth mode enforces login, PKCE S256, silent token refresh, and logout."""
    cfg_path = make_test_config(auth_mode="oauth")
    fernet_key = Fernet.generate_key().decode("ascii")
    store = EncryptedSessionStore(tmp_path / "sessions.db", fernet_key)
    refreshed_called = {"count": 0}

    def oauth_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/login/oauth/access_token":
            form = parse_qs(request.content.decode("utf-8"))
            if form.get("grant_type") == ["authorization_code"]:
                assert form.get("code") == ["auth-code-1"]
                assert form.get("code_verifier")
                return httpx.Response(
                    200,
                    json={
                        "access_token": "oauth-token-v1",
                        "refresh_token": "refresh-token-v1",
                        "expires_in": 30,  # within 60s refresh window
                    },
                )
            if form.get("grant_type") == ["refresh_token"]:
                refreshed_called["count"] += 1
                assert form.get("refresh_token") == ["refresh-token-v1"]
                return httpx.Response(
                    200,
                    json={
                        "access_token": "oauth-token-v2",
                        "refresh_token": "refresh-token-v2",
                        "expires_in": 3600,
                    },
                )
        if request.url.path == "/api/v1/user":
            assert request.headers["Authorization"] == "Bearer oauth-token-v1"
            return httpx.Response(200, json={"login": "rounak", "full_name": "Rounak Bajpayee", "avatar_url": ""})
        raise AssertionError(f"Unexpected OAuth request: {request.method} {request.url}")

    provider = make_oauth_provider(oauth_handler)

    def gitea_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path in {"/api/v1/user/repos", "/api/v1/repos/issues/search"}:
            return httpx.Response(200, json=[])
        raise AssertionError(f"Unexpected Gitea request: {request.url}")

    app = create_app(
        config_path=cfg_path,
        secrets_override=RuntimeSecrets(
            gitea_token="bot-token-must-not-be-used",
            oauth_client_id="cid-123",
            oauth_client_secret="csec-456",
            session_encryption_key=fernet_key,
            voice_shared_key=b"k" * 32,
        ),
        session_store=store,
        oauth_provider=provider,
        gitea_client=GiteaClient(
            "https://gitea.example.test",
            "oauth-token-v2",
            auth_scheme="Bearer",
            client=httpx.Client(transport=httpx.MockTransport(gitea_handler)),
        ),
    )
    client = TestClient(app)

    assert client.get("/api/state").status_code == 401
    assert client.post("/api/dictation", content=b"\x01\x00" * 100).status_code == 401
    me_before = client.get("/api/auth/me").json()
    assert me_before["authenticated"] is False

    login_resp = client.get("/auth/login", follow_redirects=False)
    assert login_resp.status_code == 302
    loc = urlparse(login_resp.headers["location"])
    qs = parse_qs(loc.query)
    assert loc.path == "/login/oauth/authorize"
    assert qs["code_challenge_method"] == ["S256"]
    assert "write:issue" in qs["scope"][0]

    cb_resp = client.get(
        "/auth/callback",
        params={"code": "auth-code-1", "state": qs["state"][0]},
        follow_redirects=False,
    )
    assert cb_resp.status_code == 302
    assert "tt_session=" in cb_resp.headers.get("set-cookie", "")
    assert "httponly" in cb_resp.headers.get("set-cookie", "").lower()

    me_after = client.get("/api/auth/me").json()
    assert me_after["authenticated"] is True
    assert me_after["user"]["login"] == "rounak"
    assert refreshed_called["count"] == 1

    assert client.get("/api/state").status_code == 200
    assert client.post("/auth/logout").status_code == 200
    assert client.get("/api/state").status_code == 401


def test_oauth_next_path_migration_and_open_redirect_protection(
    tmp_path: Path,
    make_test_config: Callable[..., Path],
    make_oauth_provider: Callable[..., GiteaOAuthProvider],
) -> None:
    """Legacy oauth_states DB migrates safely, valid relative next survives OAuth, and external URLs fall back to /."""
    db_path = tmp_path / "legacy_sessions.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE oauth_states (
            state TEXT PRIMARY KEY,
            code_verifier_enc BLOB NOT NULL,
            redirect_uri TEXT NOT NULL,
            expires_at INTEGER NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()

    fernet_key = Fernet.generate_key().decode("ascii")
    store = EncryptedSessionStore(db_path, fernet_key)

    deep_link = "/?issue=rounak%2FTicket-Tracker%232&repo=Ticket-Tracker&stage=needs-triage&desc=1"
    st = store.create_oauth_state(
        code_verifier="v1",
        redirect_uri="https://tickets.example/auth/callback",
        next_path=deep_link,
    )
    verifier, redirect_uri, stored_next = store.consume_oauth_state(st)
    assert verifier == "v1"
    assert redirect_uri == "https://tickets.example/auth/callback"
    assert stored_next == deep_link

    assert sanitize_next_path(deep_link) == deep_link
    assert sanitize_next_path("/") == "/"
    assert sanitize_next_path("") == "/"
    assert sanitize_next_path(None) == "/"
    for bad in [
        "//evil.com",
        "//evil.com/path",
        "https://evil.com",
        "http://evil.com/?issue=1",
        "/\\evil.com",
        "/?a=1\r\nSet-Cookie: pwn=1",
        "/?a=1\nLocation: https://evil.com",
        "/?a=1\x00evil",
        "javascript:alert(1)",
        "/" + ("a" * 512),
    ]:
        assert sanitize_next_path(bad) == "/", f"Expected '/' for {bad!r}"

    cfg_path = make_test_config(auth_mode="oauth")

    def oauth_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/login/oauth/access_token":
            return httpx.Response(
                200,
                json={"access_token": "tok-1", "refresh_token": "ref-1", "expires_in": 3600},
            )
        if request.url.path == "/api/v1/user":
            return httpx.Response(200, json={"login": "rounak", "full_name": "Rounak", "avatar_url": ""})
        raise AssertionError(f"Unexpected OAuth request: {request.url}")

    provider = make_oauth_provider(oauth_handler)
    app = create_app(
        config_path=cfg_path,
        secrets_override=RuntimeSecrets(
            oauth_client_id="cid-123",
            oauth_client_secret="csec-456",
            session_encryption_key=fernet_key,
        ),
        session_store=store,
        oauth_provider=provider,
    )
    client = TestClient(app)

    login_resp = client.get("/auth/login", params={"next": deep_link}, follow_redirects=False)
    assert login_resp.status_code == 302
    state_val = parse_qs(urlparse(login_resp.headers["location"]).query)["state"][0]
    cb_resp = client.get("/auth/callback", params={"code": "c1", "state": state_val}, follow_redirects=False)
    assert cb_resp.status_code == 302
    assert cb_resp.headers["location"] == deep_link

    for payload in ["//evil.com", "https://evil.com", "/\\evil.com", "/?x=1\r\nX-Injected: yes"]:
        bad_login = client.get("/auth/login", params={"next": payload}, follow_redirects=False)
        assert bad_login.status_code == 302
        bad_state = parse_qs(urlparse(bad_login.headers["location"]).query)["state"][0]
        bad_cb = client.get("/auth/callback", params={"code": "c2", "state": bad_state}, follow_redirects=False)
        assert bad_cb.status_code == 302
        assert bad_cb.headers["location"] == "/", f"Open redirect not stripped for {payload!r}"


def test_settings_endpoints_require_auth_in_oauth_mode_and_prevent_downgrade(
    tmp_path: Path,
    make_test_config: Callable[..., Path],
    make_oauth_provider: Callable[..., GiteaOAuthProvider],
) -> None:
    """Settings endpoints return 401 unauthenticated in OAuth mode and PUT /api/config cannot downgrade OAuth."""
    cfg_path = make_test_config(auth_mode="oauth")
    fernet_key = Fernet.generate_key().decode("ascii")
    store = EncryptedSessionStore(tmp_path / "sessions.db", fernet_key)

    sentinel_secrets = RuntimeSecrets(
        gitea_token="SECRET_GITEA_TOK_999",
        voice_shared_key=b"V" * 32,
        oauth_client_id="SECRET_CID_999",
        oauth_client_secret="SECRET_CSEC_999",
        session_encryption_key=fernet_key,
    )

    def oauth_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/login/oauth/access_token":
            return httpx.Response(
                200,
                json={"access_token": "SECRET_ACC_999", "refresh_token": "SECRET_REF_999", "expires_in": 3600},
            )
        if request.url.path == "/api/v1/user":
            return httpx.Response(200, json={"login": "rounak", "full_name": "Rounak", "avatar_url": ""})
        raise AssertionError(f"Unexpected OAuth call: {request.url}")

    provider = make_oauth_provider(
        oauth_handler,
        client_id=sentinel_secrets.oauth_client_id,
        client_secret=sentinel_secrets.oauth_client_secret,
    )
    app = create_app(
        config_path=cfg_path,
        secrets_override=sentinel_secrets,
        session_store=store,
        oauth_provider=provider,
    )
    client = TestClient(app)

    base_cfg = load_app_config(cfg_path)
    base_cfg["auth"].pop("session_db_path", None)
    assert client.put("/api/config", json=base_cfg).status_code == 401
    assert client.post("/api/config/reset").status_code == 401
    assert client.get("/api/settings/diagnostics").status_code == 401
    assert client.post("/api/settings/test-dictation", json={}).status_code == 401

    login_resp = client.get("/auth/login", follow_redirects=False)
    st = parse_qs(urlparse(login_resp.headers["location"]).query)["state"][0]
    cb_resp = client.get("/auth/callback", params={"code": "ok", "state": st}, follow_redirects=False)
    assert cb_resp.status_code == 302

    downgrade_payload = json.loads(json.dumps(base_cfg))
    downgrade_payload["auth"]["mode"] = "token"
    downgrade_payload["branding"]["title"] = "OAuth Protected"
    put_resp = client.put("/api/config", json=downgrade_payload)
    assert put_resp.status_code == 200
    assert put_resp.json()["auth"]["mode"] == "oauth"
    assert put_resp.json()["branding"]["title"] == "OAuth Protected"
    assert load_app_config(cfg_path)["auth"]["mode"] == "oauth"

    diag_resp = client.get("/api/settings/diagnostics")
    assert diag_resp.status_code == 200
    diag = diag_resp.json()
    assert diag["user"]["login"] == "rounak"
    assert diag["auth_mode"] == "oauth"
    assert diag["oauth_configured"] is True
    assert diag["voice_key_configured"] is True
    assert diag["session_expires_at"]
    assert diag["gitea_url"] == "https://gitea.example.test"
    assert diag["dictation_core_url"] == "http://198.51.100.10:8790"
    raw_diag = json.dumps(diag)
    for secret in [
        "SECRET_GITEA_TOK_999",
        "SECRET_CID_999",
        "SECRET_CSEC_999",
        "SECRET_ACC_999",
        "SECRET_REF_999",
        fernet_key,
        "VVVVVVVV",
    ]:
        assert secret not in raw_diag
