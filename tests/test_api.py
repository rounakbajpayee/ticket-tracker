"""GiteaClient, DictationClient, FastAPI endpoint, static asset, and frontend JS unit tests."""

from __future__ import annotations

import hashlib
import hmac
import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from ticket_tracker.config import RuntimeSecrets, load_app_config, save_app_config
from ticket_tracker.dictation_client import DictationClient, sign_voice_request
from ticket_tracker.gitea_client import GiteaClient
from ticket_tracker.server import create_app

REPO_ROOT = Path(__file__).resolve().parents[1]


def _run_node_script(script: str) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available in PATH")
    proc = subprocess.run(
        [node, "-e", script],
        capture_output=True,
        text=True,
        check=True,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    return proc.stdout


def test_gitea_auto_discovery_create_and_triage_swap() -> None:
    """GiteaClient discovers repos, filters excluded repos, routes new-idea, and preserves labels on triage swap."""
    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8")) if request.content else None
        calls.append((request.method, request.url.path, body))

        if request.method == "GET" and request.url.path == "/api/v1/user/repos":
            return httpx.Response(
                200,
                json=[
                    {
                        "full_name": "rounak/edge-fleet",
                        "name": "edge-fleet",
                        "owner": {"login": "rounak"},
                        "has_issues": True,
                    },
                    {
                        "full_name": "rounak/software-factory",
                        "name": "software-factory",
                        "owner": {"login": "rounak"},
                        "has_issues": True,
                    },
                    {
                        "full_name": "rounak/archived-demo",
                        "name": "archived-demo",
                        "owner": {"login": "rounak"},
                        "has_issues": True,
                    },
                    {
                        "full_name": "rounak/no-issues",
                        "name": "no-issues",
                        "owner": {"login": "rounak"},
                        "has_issues": False,
                    },
                ],
            )
        if request.method == "GET" and request.url.path == "/api/v1/repos/issues/search":
            return httpx.Response(
                200,
                json=[
                    {
                        "number": 19,
                        "title": "WireGuard drops",
                        "body": "Observed after lease renew.",
                        "created_at": "2026-12-10T00:00:00Z",
                        "updated_at": "2026-12-10T00:00:00Z",
                        "html_url": "https://gitea.example.test/rounak/edge-fleet/issues/19",
                        "user": {"login": "rounak"},
                        "repository": {"full_name": "rounak/edge-fleet", "name": "edge-fleet"},
                        "labels": [{"id": 1, "name": "bug"}, {"id": 2, "name": "needs-triage"}],
                    },
                    {
                        "number": 99,
                        "title": "Excluded repo issue",
                        "body": "Should be filtered out.",
                        "created_at": "2026-12-10T00:00:00Z",
                        "repository": {"full_name": "rounak/archived-demo", "name": "archived-demo"},
                        "labels": [],
                    },
                ],
            )
        if request.method == "GET" and request.url.path == "/api/v1/repos/rounak/software-factory/labels":
            return httpx.Response(
                200,
                json=[{"id": 10, "name": "new-idea"}, {"id": 11, "name": "needs-triage"}],
            )
        if request.method == "POST" and request.url.path == "/api/v1/repos/rounak/software-factory/issues":
            assert body is not None
            return httpx.Response(
                201,
                json={
                    "number": 42,
                    "title": body["title"],
                    "body": body["body"],
                    "created_at": "2026-12-20T00:00:00Z",
                    "html_url": "https://gitea.example.test/rounak/software-factory/issues/42",
                    "user": {"login": "agents"},
                    "labels": [{"id": 10, "name": "new-idea"}, {"id": 11, "name": "needs-triage"}],
                },
            )
        if request.method == "GET" and request.url.path == "/api/v1/repos/rounak/edge-fleet/issues/19":
            label_rows = (
                [{"id": 1, "name": "bug"}, {"id": 3, "name": "ready-for-agent"}]
                if any(m == "PUT" for m, _, _ in calls)
                else [{"id": 1, "name": "bug"}, {"id": 2, "name": "needs-triage"}]
            )
            return httpx.Response(
                200,
                json={
                    "number": 19,
                    "title": "WireGuard drops",
                    "body": "Observed after lease renew.",
                    "created_at": "2026-12-10T00:00:00Z",
                    "user": {"login": "rounak"},
                    "labels": label_rows,
                },
            )
        if request.method == "GET" and request.url.path == "/api/v1/repos/rounak/edge-fleet/labels":
            return httpx.Response(
                200,
                json=[
                    {"id": 1, "name": "bug"},
                    {"id": 2, "name": "needs-triage"},
                    {"id": 3, "name": "ready-for-agent"},
                ],
            )
        if request.method == "PUT" and request.url.path == "/api/v1/repos/rounak/edge-fleet/issues/19/labels":
            assert body == {"labels": [1, 3]}
            return httpx.Response(200, json=[{"id": 1, "name": "bug"}, {"id": 3, "name": "ready-for-agent"}])
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    client = GiteaClient(
        "https://gitea.example.test",
        "test-token",
        exclude_repos=["archived-demo"],
        new_idea_repo="software-factory",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    repos = client.discover_repos()
    assert [r["name"] for r in repos] == ["edge-fleet", "software-factory"]

    issues = client.list_open_issues(repos=repos)
    assert len(issues) == 1
    assert issues[0]["description"] == "Observed after lease renew."
    assert issues[0]["triage"] == "needs-triage"

    created = client.create_issue(
        repo="edge-fleet",
        issue_type="new-idea",
        title="Nightly digest",
        description="Post stale counts daily.",
        triage_label="needs-triage",
    )
    assert created["full_repo"] == "rounak/software-factory"
    assert created["type"] == "new-idea"
    assert created["description"] == "Post stale counts daily."

    updated = client.set_triage_label(
        owner="rounak",
        repo="edge-fleet",
        number=19,
        new_triage_label="ready-for-agent",
    )
    assert updated["triage"] == "ready-for-agent"
    assert "bug" in updated["labels"]


def test_dictation_client_signs_hmac_and_transcribes() -> None:
    """DictationClient computes HMAC-SHA256 headers and returns transcript text."""
    shared_key = b"k" * 32
    sample_pcm = b"\x00\x01" * 320

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/core/transcribe_dictation"
        assert request.url.query == b"retry_count=1"
        canonical_path = f"{request.url.path}?{request.url.query.decode('ascii')}"
        ts = request.headers["X-Voice-Timestamp"]
        nonce = request.headers["X-Voice-Nonce"]
        sig = request.headers["X-Voice-Signature"]
        digest = hashlib.sha256(request.content).hexdigest()
        canonical = f"{ts}.{nonce}.POST.{canonical_path}.{digest}"
        expected = hmac.new(shared_key, canonical.encode("utf-8"), hashlib.sha256).hexdigest()
        assert hmac.compare_digest(sig, expected)
        return httpx.Response(200, json={"text": "Fix router DHCP keepalive"})

    client = DictationClient(
        "http://198.51.100.10:8790",
        shared_key,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    result = client.transcribe_pcm(sample_pcm)
    assert result["text"] == "Fix router DHCP keepalive"

    hdrs = sign_voice_request(
        shared_key,
        "POST",
        "/core/transcribe_dictation",
        sample_pcm,
        timestamp=1700000000,
        nonce="abc",
    )
    assert hdrs["X-Voice-Timestamp"] == "1700000000"
    assert hdrs["X-Voice-Nonce"] == "abc"


def test_fastapi_endpoints_end_to_end(make_test_config: Callable[..., Path]) -> None:
    """Core FastAPI endpoints serve HTML, health, config, state, issue create/close, and dictation."""
    cfg_path = make_test_config()

    def gitea_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/user/repos":
            return httpx.Response(
                200,
                json=[
                    {
                        "full_name": "rounak/software-factory",
                        "name": "software-factory",
                        "owner": {"login": "rounak"},
                        "has_issues": True,
                    }
                ],
            )
        if request.url.path == "/api/v1/repos/issues/search":
            return httpx.Response(200, json=[])
        if request.url.path == "/api/v1/repos/rounak/software-factory/labels":
            return httpx.Response(200, json=[{"id": 1, "name": "bug"}, {"id": 2, "name": "needs-triage"}])
        if request.method == "POST" and request.url.path == "/api/v1/repos/rounak/software-factory/issues":
            payload = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                201,
                json={
                    "number": 7,
                    "title": payload["title"],
                    "body": payload["body"],
                    "created_at": "2026-12-20T00:00:00Z",
                    "user": {"login": "agents"},
                    "labels": [{"id": 1, "name": "bug"}, {"id": 2, "name": "needs-triage"}],
                },
            )
        if request.method == "PATCH" and request.url.path == "/api/v1/repos/rounak/software-factory/issues/7":
            payload = json.loads(request.content.decode("utf-8"))
            assert payload == {"state": "closed"}
            return httpx.Response(
                200,
                json={
                    "number": 7,
                    "state": "closed",
                    "title": "Test issue",
                    "body": "Body details here",
                    "created_at": "2026-12-20T00:00:00Z",
                    "user": {"login": "agents"},
                    "labels": [{"id": 1, "name": "bug"}, {"id": 2, "name": "needs-triage"}],
                },
            )
        raise AssertionError(f"Unexpected Gitea call: {request.method} {request.url}")

    def voice_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"text": "Spoken ticket text"})

    app = create_app(
        config_path=cfg_path,
        secrets_override=RuntimeSecrets(gitea_token="tok", voice_shared_key=b"s" * 32),
        gitea_client=GiteaClient(
            "https://gitea.example.test",
            "tok",
            client=httpx.Client(transport=httpx.MockTransport(gitea_handler)),
        ),
        dictation_client=DictationClient(
            "http://198.51.100.10:8790",
            b"s" * 32,
            client=httpx.Client(transport=httpx.MockTransport(voice_handler)),
        ),
    )
    client = TestClient(app)

    assert client.get("/").status_code == 200
    assert client.get("/font.css").status_code == 200

    health = client.get("/api/health").json()
    assert health["ok"] is True

    cfg_resp = client.get("/api/config").json()
    assert cfg_resp["branding"]["title"] == "Ticket Tracker"
    assert "dictation_core_url" not in cfg_resp["routing"]

    state_resp = client.get("/api/state").json()
    assert len(state_resp["repos"]) == 1
    assert state_resp["issues"] == []

    post_resp = client.post(
        "/api/issues",
        json={
            "repo": "software-factory",
            "type": "bug",
            "title": "Test issue",
            "description": "Body details here",
            "triage": "needs-triage",
        },
    )
    assert post_resp.status_code == 201
    assert post_resp.json()["issue"]["description"] == "Body details here"

    close_resp = client.post("/api/issues/rounak/software-factory/7/close")
    assert close_resp.status_code == 200
    assert close_resp.json()["issue"]["id"] == 7

    dict_resp = client.post(
        "/api/dictation",
        content=b"\x01\x00" * 320,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert dict_resp.status_code == 200
    assert dict_resp.json() == {"text": "Spoken ticket text"}


def test_dictation_disabled_by_config_returns_403(make_test_config: Callable[..., Path]) -> None:
    """POST /api/dictation returns 403 when voice is disabled in config."""
    cfg_path = make_test_config(enable_voice=False, auth_mode="token")
    app = create_app(
        config_path=cfg_path,
        secrets_override=RuntimeSecrets(gitea_token="tok", voice_shared_key=b"s" * 32),
        dictation_client=DictationClient("http://198.51.100.10:8790", b"s" * 32),
    )
    client = TestClient(app)
    resp = client.post("/api/dictation", content=b"\x01\x00" * 320)
    assert resp.status_code == 403


def test_gitea_client_visibility_modes_all_repos_and_custom_type_labels() -> None:
    """GiteaClient supports denylist/allowlist modes, returns all_repos in load_state(), and custom type_labels."""
    raw_repos = [
        {
            "full_name": "rounak/alpha",
            "name": "alpha",
            "owner": {"login": "rounak"},
            "has_issues": True,
            "open_issues_count": 2,
        },
        {
            "full_name": "rounak/beta",
            "name": "beta",
            "owner": {"login": "rounak"},
            "has_issues": True,
            "open_issues_count": 1,
        },
        {
            "full_name": "rounak/gamma",
            "name": "gamma",
            "owner": {"login": "rounak"},
            "has_issues": True,
            "open_issues_count": 3,
        },
    ]
    raw_issues = [
        {
            "number": 1,
            "title": "Alpha task",
            "body": "Body",
            "created_at": "2026-12-10T00:00:00Z",
            "updated_at": "2026-12-10T00:00:00Z",
            "repository": {"full_name": "rounak/alpha", "name": "alpha"},
            "user": {"login": "rounak"},
            "labels": [{"id": 1, "name": "chore"}, {"id": 2, "name": "needs-triage"}],
        },
        {
            "number": 2,
            "title": "Beta bug",
            "body": "Body",
            "created_at": "2026-12-10T00:00:00Z",
            "updated_at": "2026-12-10T00:00:00Z",
            "repository": {"full_name": "rounak/beta", "name": "beta"},
            "user": {"login": "rounak"},
            "labels": [{"id": 3, "name": "bug"}, {"id": 2, "name": "needs-triage"}],
        },
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/user/repos":
            return httpx.Response(200, json=raw_repos)
        if request.url.path == "/api/v1/repos/issues/search":
            return httpx.Response(200, json=raw_issues)
        raise AssertionError(f"Unexpected call: {request.method} {request.url}")

    deny_client = GiteaClient(
        "https://gitea.example.test",
        "tok",
        repo_visibility_mode="denylist",
        exclude_repos=["beta"],
        type_labels=["bug", "chore"],
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    deny_state = deny_client.load_state()
    assert [r["name"] for r in deny_state["all_repos"]] == ["alpha", "beta", "gamma"]
    assert [r["name"] for r in deny_state["repos"]] == ["alpha", "gamma"]
    assert len(deny_state["issues"]) == 1
    assert deny_state["issues"][0]["repo"] == "alpha"
    assert deny_state["issues"][0]["type"] == "chore"

    allow_client = GiteaClient(
        "https://gitea.example.test",
        "tok",
        repo_visibility_mode="allowlist",
        include_repos=["rounak/beta"],
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    allow_state = allow_client.load_state()
    assert [r["name"] for r in allow_state["all_repos"]] == ["alpha", "beta", "gamma"]
    assert [r["name"] for r in allow_state["repos"]] == ["beta"]
    assert [i["repo"] for i in allow_state["issues"]] == ["beta"]

    empty_allow = GiteaClient(
        "https://gitea.example.test",
        "tok",
        repo_visibility_mode="allowlist",
        include_repos=[],
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    empty_state = empty_allow.load_state()
    assert [r["name"] for r in empty_state["all_repos"]] == ["alpha", "beta", "gamma"]
    assert empty_state["repos"] == []
    assert empty_state["issues"] == []


def test_config_put_validation_422_rollback_persistence_state_filter_and_reset(
    make_test_config: Callable[..., Path],
) -> None:
    """PUT /api/config rejects invalid payloads with 422, persists atomically, updates /api/state, and resets."""
    cfg_path = make_test_config(auth_mode="token")
    sample_repos = [
        {
            "full_name": "rounak/alpha",
            "name": "alpha",
            "owner": {"login": "rounak"},
            "has_issues": True,
            "open_issues_count": 1,
        },
        {
            "full_name": "rounak/beta",
            "name": "beta",
            "owner": {"login": "rounak"},
            "has_issues": True,
            "open_issues_count": 1,
        },
        {
            "full_name": "rounak/software-factory",
            "name": "software-factory",
            "owner": {"login": "rounak"},
            "has_issues": True,
            "open_issues_count": 0,
        },
    ]
    sample_issues = [
        {
            "number": 1,
            "title": "Alpha bug",
            "body": "Details",
            "created_at": "2026-12-10T00:00:00Z",
            "updated_at": "2026-12-10T00:00:00Z",
            "repository": {"full_name": "rounak/alpha", "name": "alpha"},
            "user": {"login": "rounak"},
            "labels": [{"id": 1, "name": "bug"}, {"id": 2, "name": "needs-triage"}],
        },
        {
            "number": 2,
            "title": "Beta bug",
            "body": "Details",
            "created_at": "2026-12-10T00:00:00Z",
            "updated_at": "2026-12-10T00:00:00Z",
            "repository": {"full_name": "rounak/beta", "name": "beta"},
            "user": {"login": "rounak"},
            "labels": [{"id": 1, "name": "bug"}, {"id": 2, "name": "needs-triage"}],
        },
    ]

    def gitea_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/user/repos":
            return httpx.Response(200, json=sample_repos)
        if request.url.path == "/api/v1/repos/issues/search":
            return httpx.Response(200, json=sample_issues)
        raise AssertionError(f"Unexpected Gitea call: {request.method} {request.url}")

    app = create_app(
        config_path=cfg_path,
        secrets_override=RuntimeSecrets(gitea_token="tok"),
        gitea_client=GiteaClient(
            "https://gitea.example.test",
            "tok",
            client=httpx.Client(transport=httpx.MockTransport(gitea_handler)),
        ),
    )
    client = TestClient(app)

    before_disk = cfg_path.read_text(encoding="utf-8")
    valid_payload = load_app_config(cfg_path)
    valid_payload["auth"].pop("session_db_path", None)

    invalid_cases = []
    c1 = json.loads(json.dumps(valid_payload))
    c1["palettes"]["dark"]["page"] = "#12345"
    invalid_cases.append(c1)

    c2 = json.loads(json.dumps(valid_payload))
    c2["routing"]["dictation_core_url"] = "file:///etc/passwd"
    invalid_cases.append(c2)

    c3 = json.loads(json.dumps(valid_payload))
    c3["routing"]["gitea_url"] = "javascript:alert(1)"
    invalid_cases.append(c3)

    c4 = json.loads(json.dumps(valid_payload))
    c4["routing"]["triage_labels"] = []
    invalid_cases.append(c4)

    c5 = json.loads(json.dumps(valid_payload))
    c5["behavior"]["default_ticket_type"] = "nonexistent"
    invalid_cases.append(c5)

    c6 = json.loads(json.dumps(valid_payload))
    c6["GITEA_OAUTH_CLIENT_SECRET"] = "nope"
    invalid_cases.append(c6)

    for bad in invalid_cases:
        resp = client.put("/api/config", json=bad)
        assert resp.status_code == 422, f"Expected 422, got {resp.status_code}: {resp.text}"
        assert cfg_path.read_text(encoding="utf-8") == before_disk

    bad_json_resp = client.put(
        "/api/config",
        content=b"{not-json",
        headers={"Content-Type": "application/json"},
    )
    assert bad_json_resp.status_code == 422
    assert cfg_path.read_text(encoding="utf-8") == before_disk

    deny_payload = json.loads(json.dumps(valid_payload))
    deny_payload["branding"]["title"] = "Custom Tracker"
    deny_payload["routing"]["repo_visibility_mode"] = "denylist"
    deny_payload["routing"]["exclude_repos"] = ["beta"]
    put_ok = client.put("/api/config", json=deny_payload)
    assert put_ok.status_code == 200
    assert put_ok.json()["branding"]["title"] == "Custom Tracker"
    assert client.get("/api/config").json()["branding"]["title"] == "Custom Tracker"

    state_deny = client.get("/api/state").json()
    assert [r["name"] for r in state_deny["all_repos"]] == ["alpha", "beta", "software-factory"]
    assert [r["name"] for r in state_deny["repos"]] == ["alpha", "software-factory"]
    assert [i["repo"] for i in state_deny["issues"]] == ["alpha"]

    allow_payload = json.loads(json.dumps(deny_payload))
    allow_payload["routing"]["repo_visibility_mode"] = "allowlist"
    allow_payload["routing"]["include_repos"] = ["beta"]
    assert client.put("/api/config", json=allow_payload).status_code == 200

    state_allow = client.get("/api/state").json()
    assert [r["name"] for r in state_allow["all_repos"]] == ["alpha", "beta", "software-factory"]
    assert [r["name"] for r in state_allow["repos"]] == ["beta"]
    assert [i["repo"] for i in state_allow["issues"]] == ["beta"]

    reset_resp = client.post("/api/config/reset")
    assert reset_resp.status_code == 200
    assert reset_resp.json()["branding"]["title"] == "Ticket Tracker"
    assert reset_resp.json()["routing"]["repo_visibility_mode"] == "denylist"
    assert reset_resp.json()["routing"]["exclude_repos"] == []
    assert reset_resp.json()["auth"]["mode"] == "token"


def test_diagnostics_probe_and_test_dictation_happy_and_error_paths(
    make_test_config: Callable[..., Path],
) -> None:
    """Diagnostics probes omit Authorization on /api/v1/version and report upstream errors cleanly."""
    cfg_path = make_test_config(auth_mode="token")
    recorded_urls: list[str] = []
    version_auth_headers: list[str | None] = []
    mode = {"dictation": "ok", "gitea": "ok"}

    def probe_handler(request: httpx.Request) -> httpx.Response:
        recorded_urls.append(str(request.url))
        if request.url.path == "/health":
            if mode["dictation"] == "ok":
                return httpx.Response(200, json={"status": "ok"})
            if mode["dictation"] == "error":
                return httpx.Response(503, text="model loading")
            if mode["dictation"] == "timeout":
                raise httpx.ReadTimeout("timed out")
        if request.url.path == "/api/v1/version":
            version_auth_headers.append(request.headers.get("Authorization"))
            if mode["gitea"] == "ok":
                return httpx.Response(200, json={"version": "1.22.0"})
            if mode["gitea"] == "502":
                return httpx.Response(502, text="bad gateway")
            if mode["gitea"] == "transport_error":
                raise httpx.ConnectError("connection refused")
        raise AssertionError(f"Unexpected probe request: {request.method} {request.url}")

    shared_http = httpx.Client(transport=httpx.MockTransport(probe_handler))
    app = create_app(
        config_path=cfg_path,
        secrets_override=RuntimeSecrets(gitea_token="SUPER_SECRET_TOK", voice_shared_key=b"Z" * 32),
        gitea_client=GiteaClient("https://gitea.example.test", "SUPER_SECRET_TOK", client=shared_http),
        dictation_client=DictationClient("http://198.51.100.10:8790", b"Z" * 32, client=shared_http),
    )
    client = TestClient(app)

    ok_resp = client.post("/api/settings/test-dictation", json={})
    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert body["ok"] is True
    assert body["status_code"] == 200
    assert isinstance(body["latency_ms"], int)
    assert "http://198.51.100.10:8790/health" in recorded_urls

    mode["dictation"] = "error"
    err_resp = client.post("/api/settings/test-dictation", json={"url": "http://198.51.100.10:8790"})
    assert err_resp.status_code == 200
    assert err_resp.json()["ok"] is False
    assert err_resp.json()["status_code"] == 503

    mode["dictation"] = "timeout"
    to_resp = client.post("/api/settings/test-dictation", json={"url": "http://198.51.100.10:8790"})
    assert to_resp.status_code == 200
    assert to_resp.json()["ok"] is False
    assert to_resp.json()["status_code"] is None
    assert "timed out" in to_resp.json()["detail"].lower()

    for bad_url in [
        "file:///etc/passwd",
        "http://169.254.169.254",
        "http://[fe80::1]:8790",
        "http://198.51.100.10:8790?a=1",
        "http://198.51.100.10:8790#frag",
        "http://user:pass@198.51.100.10:8790",
    ]:
        bad_resp = client.post("/api/settings/test-dictation", json={"url": bad_url})
        assert bad_resp.status_code == 422, f"Expected 422 for {bad_url!r}, got {bad_resp.status_code}"

    mode["dictation"] = "ok"
    mode["gitea"] = "ok"
    diag_probe = client.get("/api/settings/diagnostics", params={"probe": "1"})
    assert diag_probe.status_code == 200
    dp = diag_probe.json()
    assert dp["probes"]["gitea"]["ok"] is True
    assert dp["probes"]["gitea"]["status_code"] == 200
    assert dp["probes"]["dictation"]["ok"] is True
    assert "https://gitea.example.test/api/v1/version" in recorded_urls
    assert version_auth_headers == [None], f"Token leaked on /api/v1/version probe: {version_auth_headers}"
    assert "SUPER_SECRET_TOK" not in json.dumps(dp)
    assert "ZZZZZZ" not in json.dumps(dp)

    mode["gitea"] = "502"
    diag_502 = client.get("/api/settings/diagnostics", params={"probe": "1"})
    assert diag_502.status_code == 200
    dp_502 = diag_502.json()
    assert dp_502["probes"]["gitea"]["ok"] is False
    assert dp_502["probes"]["gitea"]["status_code"] == 502
    assert "502" in dp_502["probes"]["gitea"]["detail"]
    assert all(h is None for h in version_auth_headers)

    mode["gitea"] = "transport_error"
    diag_err = client.get("/api/settings/diagnostics", params={"probe": "1"})
    assert diag_err.status_code == 200
    dp_err = diag_err.json()
    assert dp_err["probes"]["gitea"]["ok"] is False
    assert dp_err["probes"]["gitea"]["status_code"] is None
    assert "failed" in dp_err["probes"]["gitea"]["detail"].lower()
    assert "SUPER_SECRET_TOK" not in json.dumps(dp_err)


def test_api_state_default_and_upstream_error_paths(make_test_config: Callable[..., Path]) -> None:
    """GET /api/state hits expected Gitea endpoints and maps upstream 500/transport errors to 502/503."""
    cfg_path = make_test_config(auth_mode="token")
    recorded_urls: list[str] = []
    mode = {"state": "ok"}

    def gitea_handler(request: httpx.Request) -> httpx.Response:
        recorded_urls.append(str(request.url))
        if mode["state"] == "upstream_500":
            return httpx.Response(500, text="internal server error")
        if mode["state"] == "transport_error":
            raise httpx.ConnectError("gitea unreachable")
        if request.url.path == "/api/v1/user/repos":
            return httpx.Response(
                200,
                json=[{"full_name": "rounak/alpha", "name": "alpha", "owner": {"login": "rounak"}, "has_issues": True}],
            )
        if request.url.path == "/api/v1/repos/issues/search":
            return httpx.Response(200, json=[])
        raise AssertionError(f"Unexpected call: {request.method} {request.url}")

    app = create_app(
        config_path=cfg_path,
        secrets_override=RuntimeSecrets(gitea_token="tok"),
        gitea_client=GiteaClient(
            "https://gitea.example.test",
            "tok",
            client=httpx.Client(transport=httpx.MockTransport(gitea_handler)),
        ),
    )
    client = TestClient(app)

    resp = client.get("/api/state")
    assert resp.status_code == 200
    assert any("/api/v1/user/repos" in u for u in recorded_urls)
    assert any("/api/v1/repos/issues/search" in u for u in recorded_urls)
    assert [r["name"] for r in resp.json()["repos"]] == ["alpha"]

    mode["state"] = "upstream_500"
    resp_502 = client.get("/api/state")
    assert resp_502.status_code == 502
    assert "500" in resp_502.json()["detail"]

    mode["state"] = "transport_error"
    resp_503 = client.get("/api/state")
    assert resp_503.status_code == 503


def test_post_issues_rejects_invalid_type_and_accepts_custom_type_label(
    make_test_config: Callable[..., Path],
) -> None:
    """POST /api/issues returns 400 for an unconfigured type and 201 for a custom configured type_label."""
    cfg_path = make_test_config(auth_mode="token")
    cfg = load_app_config(cfg_path)
    cfg["auth"].pop("session_db_path", None)
    cfg["routing"]["type_labels"] = ["bug", "feature", "new-idea", "chore"]
    save_app_config(cfg, config_path=cfg_path, preserve_session_db_path=True)

    def gitea_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/user/repos":
            return httpx.Response(
                200,
                json=[{"full_name": "rounak/alpha", "name": "alpha", "owner": {"login": "rounak"}, "has_issues": True}],
            )
        if request.url.path == "/api/v1/repos/rounak/alpha/labels":
            return httpx.Response(200, json=[{"id": 10, "name": "chore"}, {"id": 11, "name": "needs-triage"}])
        if request.method == "POST" and request.url.path == "/api/v1/repos/rounak/alpha/issues":
            body = json.loads(request.content.decode("utf-8"))
            assert body["labels"] == [10, 11]
            return httpx.Response(
                201,
                json={
                    "number": 12,
                    "title": body["title"],
                    "body": body["body"],
                    "created_at": "2026-12-20T00:00:00Z",
                    "user": {"login": "rounak"},
                    "labels": [{"id": 10, "name": "chore"}, {"id": 11, "name": "needs-triage"}],
                },
            )
        raise AssertionError(f"Unexpected call: {request.method} {request.url}")

    app = create_app(
        config_path=cfg_path,
        secrets_override=RuntimeSecrets(gitea_token="tok"),
        gitea_client=GiteaClient(
            "https://gitea.example.test",
            "tok",
            client=httpx.Client(transport=httpx.MockTransport(gitea_handler)),
        ),
    )
    client = TestClient(app)

    bad_resp = client.post(
        "/api/issues",
        json={
            "repo": "alpha",
            "type": "nonexistent-type",
            "title": "Should fail",
            "description": "",
            "triage": "needs-triage",
        },
    )
    assert bad_resp.status_code == 400

    ok_resp = client.post(
        "/api/issues",
        json={
            "repo": "alpha",
            "type": "chore",
            "title": "Rotate signing key",
            "description": "Routine chore.",
            "triage": "needs-triage",
        },
    )
    assert ok_resp.status_code == 201
    assert ok_resp.json()["issue"]["type"] == "chore"
    assert ok_resp.json()["issue"]["id"] == 12


def test_repo_discovery_manual_restricts_to_include_repos_even_in_denylist_mode(
    make_test_config: Callable[..., Path],
) -> None:
    """Manual repo_discovery restricts visible repos to include_repos even when visibility mode is denylist."""
    cfg_path = make_test_config(auth_mode="token")
    raw_repos = [
        {"full_name": "rounak/alpha", "name": "alpha", "owner": {"login": "rounak"}, "has_issues": True},
        {"full_name": "rounak/beta", "name": "beta", "owner": {"login": "rounak"}, "has_issues": True},
        {"full_name": "rounak/gamma", "name": "gamma", "owner": {"login": "rounak"}, "has_issues": True},
    ]
    raw_issues = [
        {
            "number": 1,
            "title": "Alpha issue",
            "body": "",
            "created_at": "2026-12-10T00:00:00Z",
            "repository": {"full_name": "rounak/alpha", "name": "alpha"},
            "user": {"login": "rounak"},
            "labels": [{"id": 1, "name": "bug"}, {"id": 2, "name": "needs-triage"}],
        },
        {
            "number": 2,
            "title": "Beta issue",
            "body": "",
            "created_at": "2026-12-10T00:00:00Z",
            "repository": {"full_name": "rounak/beta", "name": "beta"},
            "user": {"login": "rounak"},
            "labels": [{"id": 1, "name": "bug"}, {"id": 2, "name": "needs-triage"}],
        },
    ]

    def gitea_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/user/repos":
            return httpx.Response(200, json=raw_repos)
        if request.url.path == "/api/v1/repos/issues/search":
            return httpx.Response(200, json=raw_issues)
        raise AssertionError(f"Unexpected call: {request.method} {request.url}")

    manual_client = GiteaClient(
        "https://gitea.example.test",
        "tok",
        repo_discovery="manual",
        repo_visibility_mode="denylist",
        include_repos=["beta"],
        exclude_repos=[],
        client=httpx.Client(transport=httpx.MockTransport(gitea_handler)),
    )
    loaded = manual_client.load_state()
    assert [r["name"] for r in loaded["all_repos"]] == ["alpha", "beta", "gamma"]
    assert [r["name"] for r in loaded["repos"]] == ["beta"]
    assert [i["repo"] for i in loaded["issues"]] == ["beta"]

    app = create_app(
        config_path=cfg_path,
        secrets_override=RuntimeSecrets(gitea_token="tok"),
        gitea_client=GiteaClient(
            "https://gitea.example.test",
            "tok",
            client=httpx.Client(transport=httpx.MockTransport(gitea_handler)),
        ),
    )
    client = TestClient(app)
    cfg = load_app_config(cfg_path)
    cfg["auth"].pop("session_db_path", None)
    cfg["routing"]["repo_discovery"] = "manual"
    cfg["routing"]["repo_visibility_mode"] = "denylist"
    cfg["routing"]["include_repos"] = ["rounak/beta"]
    cfg["routing"]["exclude_repos"] = []
    assert client.put("/api/config", json=cfg).status_code == 200

    st = client.get("/api/state").json()
    assert [r["name"] for r in st["all_repos"]] == ["alpha", "beta", "gamma"]
    assert [r["name"] for r in st["repos"]] == ["beta"]
    assert [i["repo"] for i in st["issues"]] == ["beta"]


def test_public_client_probe_methods_directly() -> None:
    """GiteaClient.probe_version omits Authorization and DictationClient.probe_health probes /health."""
    seen: list[tuple[str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), request.headers.get("Authorization")))
        if request.url.path == "/api/v1/version":
            return httpx.Response(200, json={"version": "1.22.0"})
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        raise AssertionError(f"Unexpected call: {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    gc = GiteaClient("https://gitea.example.test", "TOP_SECRET", client=http)
    g_res = gc.probe_version(timeout=4.0)
    assert g_res["ok"] is True
    assert g_res["status_code"] == 200

    dc = DictationClient("http://198.51.100.10:8790", b"k" * 32, client=http)
    d_res = dc.probe_health(timeout=4.0)
    assert d_res["ok"] is True
    assert d_res["status_code"] == 200

    assert seen == [
        ("https://gitea.example.test/api/v1/version", None),
        ("http://198.51.100.10:8790/health", None),
    ]


def test_static_assets_and_index_hooks_served(make_test_config: Callable[..., Path]) -> None:
    """Index loads all modular /static/ assets and exposes brand home link and preview controls."""
    cfg_path = make_test_config()
    app = create_app(
        config_path=cfg_path,
        secrets_override=RuntimeSecrets(gitea_token="t"),
    )
    client = TestClient(app)

    index_resp = client.get("/")
    assert index_resp.status_code == 200
    html = index_resp.text
    assert '<a class="brand-home-link" id="page-title" href="/"' in html
    assert 'id="compose-desc-preview-btn"' in html
    for asset_path in [
        "/static/styles.css",
        "/static/markdown.js",
        "/static/url-state.js",
        "/static/dictation.js",
        "/static/settings.js",
    ]:
        assert asset_path in html
        resp = client.get(asset_path)
        assert resp.status_code == 200, f"Expected 200 for {asset_path}"

    assert "renderMarkdown" in client.get("/static/markdown.js").text
    assert "TicketUrlState" in client.get("/static/url-state.js").text
    assert "TicketDictation" in client.get("/static/dictation.js").text
    assert "TicketSettings" in client.get("/static/settings.js").text


def test_markdown_renderer_gfm_and_xss() -> None:
    """web/markdown.js renders GFM constructs cleanly and strips all XSS vectors."""
    md_js = REPO_ROOT / "web" / "markdown.js"
    script = f"""
const assert = require("assert");
const md = require({json.dumps(str(md_js))});

const sample = [
  "# Heading 1",
  "<!-- hidden comment -->",
  "Paragraph with **bold**, *italic*, ~~strike~~, `code_with_**stars**`, and snake_case_var.",
  "",
  "- [x] Done task",
  "- [ ] Open task",
  "  - Nested bullet",
  "",
  "> Quoted line with [Gitea](https://gitea.example.test/rounak/software-factory)",
  "",
  "```python",
  "def greet(name):",
  "    return '<b>' + name + '</b>' # <!-- kept in fence -->",
  "```",
  "",
  "| Col A | Col B |",
  "| --- | ---: |",
  "| one | 42 |",
  "",
  "Visit https://tickets.example.test/api/health."
].join("\\n");

const html = md.renderMarkdown(sample);
assert(html.includes("<h1>Heading 1</h1>"), "h1");
assert(!html.includes("hidden comment"), "html comment stripped");
assert(html.includes("<strong>bold</strong>"), "bold");
assert(html.includes("<em>italic</em>"), "italic");
assert(html.includes("<del>strike</del>"), "strike");
assert(html.includes("<code>code_with_**stars**</code>"), "inline code preserved");
assert(html.includes("snake_case_var") && !html.includes("<em>case</em>"), "snake_case preserved");
assert(html.includes('type="checkbox" disabled checked'), "checked task");
assert(html.includes("<ul><li>Nested bullet</li></ul>"), "nested list");
const expectedQuote =
  '<blockquote><p>Quoted line with ' +
  '<a href="https://gitea.example.test/rounak/software-factory" ' +
  'target="_blank" rel="noopener noreferrer">Gitea</a></p></blockquote>';
assert(html.includes(expectedQuote), "blockquote + link");
assert(html.includes('<pre><code class="language-python">'), "fenced code");
assert(html.includes("&lt;!-- kept in fence --&gt;"), "comment kept inside fence");
assert(html.includes("<table><thead><tr>") && html.includes('text-align:right'), "table");
const expectedAuto =
  '<a href="https://tickets.example.test/api/health" ' +
  'target="_blank" rel="noopener noreferrer">';
assert(html.includes(expectedAuto), "autolink");

const xss = [
  "<script>alert(1)</script>",
  "<img src=x onerror=alert(2)>",
  "[bad](javascript:alert(3))",
  "[bad2](data:text/html,<script>alert(4)</script>)",
  "[bad3](vbscript:msgbox(1))"
].join("\\n");
const safe = md.renderMarkdown(xss);
assert(!safe.includes("<script>"), "no raw script");
assert(!safe.includes("<img"), "no raw img");
assert(!/href="javascript:/i.test(safe), "no javascript href");
assert(!/href="data:/i.test(safe), "no data href");
assert(!/href="vbscript:/i.test(safe), "no vbscript href");
assert(safe.includes("&lt;script&gt;alert(1)&lt;/script&gt;"), "escaped text");

assert(md.renderMarkdown("   ", "No description.").includes("No description."), "empty fallback");
console.log("MARKDOWN_TESTS_OK");
"""
    assert "MARKDOWN_TESTS_OK" in _run_node_script(script)


def test_url_state_module_parse_and_build() -> None:
    """web/url-state.js parses custom types/sort/desc params and serializes canonical query strings."""
    url_js = REPO_ROOT / "web" / "url-state.js"
    script = f"""
const assert = require("assert");
const u = require({json.dumps(str(url_js))});

const parsed = u.readUrlState(
  "?issue=rounak%2Falpha%234&repo=alpha&stage=needs-triage&type=chore&sort=newest&stale=1&q=hello&desc=1&view=detail",
  ["bug", "feature", "chore"]
);
assert.strictEqual(parsed.issue, "rounak/alpha#4");
assert.strictEqual(parsed.repo, "alpha");
assert.strictEqual(parsed.stage, "needs-triage");
assert.strictEqual(parsed.type, "chore");
assert.strictEqual(parsed.sort, "newest_first");
assert.strictEqual(parsed.stale, true);
assert.strictEqual(parsed.q, "hello");
assert.strictEqual(parsed.desc, true);
assert.strictEqual(parsed.view, "detail");

const built = u.buildUrlFromState(
  {{
    mode: "inspect",
    issueExplicit: true,
    selectedKey: "rounak/alpha#4",
    descOpen: true,
    repo: "alpha",
    triage: "needs-triage",
    type: "chore",
    sort: "newest_first",
    staleOnly: true,
    search: "hello",
    mobileView: "detail"
  }},
  {{ defaultSort: "stale_first", isMobileViewport: true }}
);
assert(built.includes("issue=rounak%2Falpha%234"));
assert(built.includes("desc=1"));
assert(built.includes("sort=newest"));
assert(built.includes("view=detail"));
console.log("URL_STATE_OK");
"""
    assert "URL_STATE_OK" in _run_node_script(script)


def test_dictation_downsample_to_16k_int16() -> None:
    """web/dictation.js downsamples 48 kHz Float32 chunks cleanly to 16 kHz Int16 PCM bytes."""
    dict_js = REPO_ROOT / "web" / "dictation.js"
    script = f"""
const assert = require("assert");
const d = require({json.dumps(str(dict_js))});

assert.strictEqual(d.downsampleTo16kInt16([], 48000).length, 0);
const chunk = new Float32Array(480);
chunk.fill(0.5);
const bytes = d.downsampleTo16kInt16([chunk], 48000);
// 480 samples @ 48 kHz -> 160 samples @ 16 kHz -> 320 Int16 bytes
assert.strictEqual(bytes.length, 320);
console.log("DICTATION_OK");
"""
    assert "DICTATION_OK" in _run_node_script(script)


def test_settings_module_normalization_and_error_formatting() -> None:
    """web/settings.js normalizes drafts, deduplicates CSV lists, and formats Pydantic error arrays."""
    settings_js = REPO_ROOT / "web" / "settings.js"
    script = f"""
const assert = require("assert");
const s = require({json.dumps(str(settings_js))});

assert.deepStrictEqual(s.parseCsvList("bug, Feature, bug,  , chore"), ["bug", "Feature", "chore"]);
assert.strictEqual(
  s.formatApiErrorDetail([{{ loc: ["routing", "gitea_url"], msg: "invalid" }}], "fallback"),
  "routing.gitea_url: invalid"
);
const draft = s.normalizeDraftFromConfig({{ behavior: {{ enable_voice: false }} }}, "http://dictation-host:8790");
assert.strictEqual(draft.behavior.voice_provider, "disabled");
assert.strictEqual(draft.behavior.enable_voice, false);
assert.strictEqual(draft.routing.dictation_core_url, "http://dictation-host:8790");
assert.strictEqual(s.THEME_PRESETS.length, 4);
console.log("SETTINGS_OK");
"""
    assert "SETTINGS_OK" in _run_node_script(script)


def test_security_headers_csrf_and_dictation_size_limit(make_test_config: Callable[..., Path]) -> None:
    """Server sets security headers, blocks cross-site mutations, and caps dictation uploads at 15 MB."""
    cfg_path = make_test_config(auth_mode="token")
    app = create_app(
        config_path=cfg_path,
        secrets_override=RuntimeSecrets(gitea_token="tok", voice_shared_key=b"k" * 32),
    )
    client = TestClient(app)

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.headers["x-content-type-options"] == "nosniff"
    assert health.headers["x-frame-options"] == "DENY"
    assert health.headers["referrer-policy"] == "no-referrer"
    csp = health.headers["content-security-policy"]
    assert "default-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp

    cross_site = client.post("/auth/logout", headers={"Sec-Fetch-Site": "cross-site"})
    assert cross_site.status_code == 403

    bad_origin = client.post("/auth/logout", headers={"Origin": "https://evil.example.test"})
    assert bad_origin.status_code == 403

    same_origin = client.post("/auth/logout", headers={"Origin": "http://testserver"})
    assert same_origin.status_code == 200

    too_big = client.post("/api/dictation", content=b"\x00" * (15 * 1024 * 1024 + 1))
    assert too_big.status_code == 413
