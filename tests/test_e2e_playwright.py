"""Real Chromium Playwright E2E tests at 1440x900 desktop and 390x844 mobile viewports."""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
from cryptography.fernet import Fernet
from fastapi import FastAPI

from ticket_tracker.config import RuntimeSecrets, load_app_config, save_app_config
from ticket_tracker.dictation_client import DictationClient
from ticket_tracker.gitea_client import GiteaClient
from ticket_tracker.server import create_app


def test_playwright_url_state_persistence_history_and_home_link(
    make_test_config: Callable[..., Path],
    run_local_server: Callable[[FastAPI], AbstractContextManager[str]],
    chromium_browser: Any,
    tracked_page_factory: Callable[..., AbstractContextManager[tuple[Any, list[str], list[str]]]],
) -> None:
    """Chromium E2E at 1440x900 and 390x844: URL state, reload, Back/Forward, home link, and OAuth ?next=."""
    cfg_path = make_test_config(auth_mode="token")

    sample_repos = [
        {
            "full_name": "rounak/Ticket-Tracker",
            "name": "Ticket-Tracker",
            "owner": {"login": "rounak"},
            "has_issues": True,
        },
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
    ]
    sample_issues = [
        {
            "number": 1,
            "title": "Render Markdown in description",
            "body": "## Summary\n- **Bold** item\n- `code`",
            "created_at": "2026-12-10T00:00:00Z",
            "updated_at": "2026-12-18T00:00:00Z",
            "html_url": "https://gitea.example.test/rounak/Ticket-Tracker/issues/1",
            "user": {"login": "rounak"},
            "repository": {"full_name": "rounak/Ticket-Tracker", "name": "Ticket-Tracker"},
            "labels": [{"id": 1, "name": "feature"}, {"id": 2, "name": "needs-triage"}],
        },
        {
            "number": 2,
            "title": "Persist view state in URL",
            "body": "Keep deep link across refreshes and **reload**.",
            "created_at": "2026-12-15T00:00:00Z",
            "updated_at": "2026-12-19T00:00:00Z",
            "html_url": "https://gitea.example.test/rounak/Ticket-Tracker/issues/2",
            "user": {"login": "rounak"},
            "repository": {"full_name": "rounak/Ticket-Tracker", "name": "Ticket-Tracker"},
            "labels": [{"id": 1, "name": "feature"}, {"id": 2, "name": "needs-triage"}],
        },
        {
            "number": 5,
            "title": "WireGuard handshake jitter",
            "body": "Check tunnel keepalive interval.",
            "created_at": "2026-12-19T00:00:00Z",
            "updated_at": "2026-12-20T00:00:00Z",
            "html_url": "https://gitea.example.test/rounak/edge-fleet/issues/5",
            "user": {"login": "rounak"},
            "repository": {"full_name": "rounak/edge-fleet", "name": "edge-fleet"},
            "labels": [{"id": 3, "name": "bug"}, {"id": 4, "name": "ready-for-agent"}],
        },
    ]

    def gitea_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/user/repos":
            return httpx.Response(200, json=sample_repos)
        if request.url.path == "/api/v1/repos/issues/search":
            return httpx.Response(200, json=sample_issues)
        if request.method == "PATCH" and request.url.path == "/api/v1/repos/rounak/Ticket-Tracker/issues/2":
            return httpx.Response(200, json={**sample_issues[1], "state": "closed"})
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

    with run_local_server(app) as base_url:
        # Desktop 1440x900
        with tracked_page_factory(chromium_browser, width=1440, height=900) as (page, console_errors, page_errors):
            page.goto(base_url, wait_until="networkidle")
            page.wait_for_selector('[data-select-key="rounak/Ticket-Tracker#2"]')
            assert urlparse(page.url).query == ""
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

            page.click('[data-select-key="rounak/Ticket-Tracker#2"]')
            assert parse_qs(urlparse(page.url).query).get("issue") == ["rounak/Ticket-Tracker#2"]

            page.select_option("#repo-filter", "Ticket-Tracker")
            page.select_option("#stage-filter", "needs-triage")
            qs = parse_qs(urlparse(page.url).query)
            assert qs.get("issue") == ["rounak/Ticket-Tracker#2"]
            assert qs.get("repo") == ["Ticket-Tracker"]
            assert qs.get("stage") == ["needs-triage"]

            page.click("#expand-desc-btn")
            page.wait_for_selector("#desc-dialog[open]")
            assert parse_qs(urlparse(page.url).query).get("desc") == ["1"]

            page.reload(wait_until="networkidle")
            page.wait_for_selector("#desc-dialog[open]")
            qs = parse_qs(urlparse(page.url).query)
            assert qs.get("issue") == ["rounak/Ticket-Tracker#2"]
            assert qs.get("repo") == ["Ticket-Tracker"]
            assert qs.get("stage") == ["needs-triage"]
            assert qs.get("desc") == ["1"]
            assert page.input_value("#repo-filter") == "Ticket-Tracker"
            assert page.input_value("#stage-filter") == "needs-triage"
            assert "Persist view state in URL" in page.inner_text("#desc-dialog-title")

            page.go_back()
            page.wait_for_function("() => !document.getElementById('desc-dialog').open")
            qs = parse_qs(urlparse(page.url).query)
            assert "desc" not in qs
            assert qs.get("issue") == ["rounak/Ticket-Tracker#2"]

            page.click('[data-select-key="rounak/Ticket-Tracker#1"]')
            assert parse_qs(urlparse(page.url).query).get("issue") == ["rounak/Ticket-Tracker#1"]
            page.go_back()
            page.wait_for_function(
                "() => new URLSearchParams(window.location.search).get('issue') === 'rounak/Ticket-Tracker#2'"
            )
            assert "Persist view state in URL" in page.inner_text("#inspector-view")

            page.click("#expand-desc-btn")
            page.wait_for_selector("#desc-dialog[open]")
            page.evaluate("document.getElementById('page-title').click()")
            page.wait_for_function(
                "() => !document.getElementById('desc-dialog').open && window.location.search === ''"
            )
            assert urlparse(page.url).path == "/"
            assert urlparse(page.url).query == ""
            assert page.input_value("#repo-filter") == "all"
            assert page.input_value("#stage-filter") == "all"

            page.select_option("#sort-select", "newest_first")
            page.select_option("#type-filter", "feature")
            page.fill("#search-input", "Persist")
            page.click("#tab-compose")
            qs = parse_qs(urlparse(page.url).query)
            assert qs.get("sort") == ["newest"]
            assert qs.get("type") == ["feature"]
            assert qs.get("q") == ["Persist"]
            assert qs.get("mode") == ["compose"]

            page.reload(wait_until="networkidle")
            page.wait_for_selector("#composer-view:not([hidden])")
            assert page.input_value("#sort-select") == "newest_first"
            assert page.input_value("#type-filter") == "feature"
            assert page.input_value("#search-input") == "Persist"

            page.click("#page-title")
            page.wait_for_function("() => window.location.search === ''")
            assert page.input_value("#sort-select") == "stale_first"
            assert page.input_value("#type-filter") == "all"
            assert page.input_value("#search-input") == ""
            assert page.get_attribute("#tab-inspect", "aria-selected") == "true"

            page.goto(f"{base_url}/?issue=rounak%2FTicket-Tracker%23999&desc=1", wait_until="networkidle")
            page.wait_for_function("() => window.location.search === ''")
            assert not page.is_hidden("#toast")
            assert "Ticket not found in open queue" in page.inner_text("#toast-msg")
            assert not page.evaluate("document.getElementById('desc-dialog').open")

            page.click('[data-select-key="rounak/Ticket-Tracker#2"]')
            assert parse_qs(urlparse(page.url).query).get("issue") == ["rounak/Ticket-Tracker#2"]
            page.click("#close-issue-btn")
            page.click("#close-issue-btn")
            page.wait_for_function(
                "() => new URLSearchParams(window.location.search).get('issue') !== 'rounak/Ticket-Tracker#2'"
            )
            next_issue = parse_qs(urlparse(page.url).query).get("issue", [""])[0]
            assert next_issue in {"rounak/Ticket-Tracker#1", "rounak/edge-fleet#5"}

            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert console_errors == [], f"Desktop console errors: {console_errors}"
            assert page_errors == [], f"Desktop page errors: {page_errors}"

        # Mobile 390x844
        with tracked_page_factory(chromium_browser, width=390, height=844) as (mpage, m_console, m_errors):
            mpage.goto(base_url, wait_until="networkidle")
            mpage.wait_for_selector('[data-select-key="rounak/Ticket-Tracker#2"]')
            assert mpage.get_attribute("#app-shell", "data-mobile-view") == "list"
            assert mpage.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

            mpage.click('[data-select-key="rounak/Ticket-Tracker#2"]')
            assert mpage.get_attribute("#app-shell", "data-mobile-view") == "detail"
            mqs = parse_qs(urlparse(mpage.url).query)
            assert mqs.get("issue") == ["rounak/Ticket-Tracker#2"]
            assert mqs.get("view") == ["detail"]
            assert mpage.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

            mpage.reload(wait_until="networkidle")
            mpage.wait_for_selector("#expand-desc-btn")
            assert mpage.get_attribute("#app-shell", "data-mobile-view") == "detail"
            assert "Persist view state in URL" in mpage.inner_text("#inspector-view")

            mpage.click("#expand-desc-btn")
            mpage.wait_for_selector("#desc-dialog[open]")
            mpage.reload(wait_until="networkidle")
            mpage.wait_for_selector("#desc-dialog[open]")

            mpage.go_back()
            mpage.wait_for_function("() => !document.getElementById('desc-dialog').open")

            mpage.click("#page-title")
            mpage.wait_for_function("() => window.location.search === ''")
            assert mpage.get_attribute("#app-shell", "data-mobile-view") == "list"
            assert mpage.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

            assert m_console == [], f"Mobile console errors: {m_console}"
            assert m_errors == [], f"Mobile page errors: {m_errors}"

    # OAuth Auth Gate ?next= deep-link check
    oauth_cfg_path = make_test_config(auth_mode="oauth", subdir="oauth_sub")
    oauth_app = create_app(
        config_path=oauth_cfg_path,
        secrets_override=RuntimeSecrets(
            oauth_client_id="cid",
            oauth_client_secret="csec",
            session_encryption_key=Fernet.generate_key().decode("ascii"),
        ),
    )
    with run_local_server(oauth_app) as oauth_base:
        with tracked_page_factory(chromium_browser, width=1440, height=900) as (opage, o_console, o_errors):
            deep_q = "/?issue=rounak%2FTicket-Tracker%232&repo=Ticket-Tracker&desc=1"
            opage.goto(f"{oauth_base}{deep_q}", wait_until="networkidle")
            opage.wait_for_selector("#auth-gate:not([hidden])")
            href = opage.get_attribute("#auth-login-btn", "href")
            assert href is not None and href.startswith("/auth/login?next=")
            assert parse_qs(urlparse(href).query).get("next") == [deep_q]

            opage.goto(f"{oauth_base}/", wait_until="networkidle")
            opage.wait_for_selector("#auth-gate:not([hidden])")
            assert opage.get_attribute("#auth-login-btn", "href") == "/auth/login"
            assert o_console == [], f"OAuth console errors: {o_console}"
            assert o_errors == [], f"OAuth page errors: {o_errors}"


def test_playwright_settings_ui_visibility_presets_export_and_reset(
    tmp_path: Path,
    make_test_config: Callable[..., Path],
    run_local_server: Callable[[FastAPI], AbstractContextManager[str]],
    chromium_browser: Any,
    tracked_page_factory: Callable[..., AbstractContextManager[tuple[Any, list[str], list[str]]]],
) -> None:
    """Chromium E2E at 1440x900 and 390x844: Settings UI, repo visibility, theme presets, export, and reset."""
    cfg_path = make_test_config(auth_mode="token")
    sample_repos = [
        {
            "full_name": "rounak/Ticket-Tracker",
            "name": "Ticket-Tracker",
            "owner": {"login": "rounak"},
            "has_issues": True,
            "open_issues_count": 1,
        },
        {
            "full_name": "rounak/edge-fleet",
            "name": "edge-fleet",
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
            "title": "Settings drawer layout",
            "body": "Mapped 1:1 to config.json",
            "created_at": "2026-12-10T00:00:00Z",
            "updated_at": "2026-12-18T00:00:00Z",
            "html_url": "https://gitea.example.test/rounak/Ticket-Tracker/issues/1",
            "user": {"login": "rounak"},
            "repository": {"full_name": "rounak/Ticket-Tracker", "name": "Ticket-Tracker"},
            "labels": [{"id": 1, "name": "feature"}, {"id": 2, "name": "needs-triage"}],
        },
        {
            "number": 5,
            "title": "WireGuard handshake jitter",
            "body": "Check tunnel keepalive interval.",
            "created_at": "2026-12-19T00:00:00Z",
            "updated_at": "2026-12-20T00:00:00Z",
            "html_url": "https://gitea.example.test/rounak/edge-fleet/issues/5",
            "user": {"login": "rounak"},
            "repository": {"full_name": "rounak/edge-fleet", "name": "edge-fleet"},
            "labels": [{"id": 3, "name": "bug"}, {"id": 4, "name": "ready-for-agent"}],
        },
    ]

    def shared_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/user/repos":
            return httpx.Response(200, json=sample_repos)
        if request.url.path == "/api/v1/repos/issues/search":
            return httpx.Response(200, json=sample_issues)
        if request.url.path == "/api/v1/version":
            return httpx.Response(200, json={"version": "1.22.0"})
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        raise AssertionError(f"Unexpected call: {request.method} {request.url}")

    shared_http = httpx.Client(transport=httpx.MockTransport(shared_handler))
    app = create_app(
        config_path=cfg_path,
        secrets_override=RuntimeSecrets(gitea_token="tok", voice_shared_key=b"k" * 32),
        gitea_client=GiteaClient("https://gitea.example.test", "tok", client=shared_http),
        dictation_client=DictationClient("http://198.51.100.10:8790", b"k" * 32, client=shared_http),
    )

    with run_local_server(app) as base_url:
        # Desktop 1440x900
        with tracked_page_factory(
            chromium_browser, width=1440, height=900, accept_downloads=True
        ) as (page, console_errors, page_errors):
            page.goto(base_url, wait_until="networkidle")
            page.wait_for_selector('[data-select-key="rounak/edge-fleet#5"]')
            assert page.locator('[data-hm-repo="edge-fleet"]').count() > 0

            page.click("#settings-btn")
            page.wait_for_selector("#settings-dialog[open]")
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

            edge_chk = page.locator('[data-repo-toggle="edge-fleet"]')
            assert edge_chk.is_checked()
            edge_chk.uncheck()
            page.click("#settings-save-btn")
            page.wait_for_function("() => !document.getElementById('settings-dialog').open")

            page.wait_for_function(
                '() => document.querySelectorAll(\'[data-select-key="rounak/edge-fleet#5"]\').length === 0'
            )
            assert page.locator('[data-hm-repo="edge-fleet"]').count() == 0
            assert page.locator('[data-select-key="rounak/Ticket-Tracker#1"]').count() == 1

            page.click("#settings-btn")
            page.wait_for_selector("#settings-dialog[open]")
            assert not page.locator('[data-repo-toggle="edge-fleet"]').is_checked()

            page.click('[data-settings-tab="appearance"]')
            accent_js = "getComputedStyle(document.documentElement).getPropertyValue('--color-accent').trim()"
            accent_before = page.evaluate(accent_js)
            page.click('[data-theme-preset="warm-paper"]')
            accent_preview = page.evaluate(accent_js)
            assert accent_preview != accent_before

            page.click("#settings-close-btn")
            page.wait_for_selector("#settings-unsaved-bar:not([hidden])")
            page.click("#settings-discard-btn")
            page.wait_for_function("() => !document.getElementById('settings-dialog').open")
            assert page.evaluate(accent_js) == accent_before

            page.click("#settings-btn")
            page.wait_for_selector("#settings-dialog[open]")
            page.click('[data-settings-tab="voice"]')
            page.click("#settings-test-dictation-btn")
            page.wait_for_function(
                "() => document.getElementById('settings-dictation-probe').textContent.includes('OK')"
            )

            page.click('[data-settings-tab="auth"]')
            page.click("#settings-test-gitea-btn")
            page.wait_for_function(
                "() => document.getElementById('settings-diag-probe-status').textContent.includes('Gitea OK')"
            )

            with page.expect_download() as dl_info:
                page.click("#settings-export-btn")
            download = dl_info.value
            assert download.suggested_filename == "config.json"
            exported_path = tmp_path / "exported_config.json"
            download.save_as(str(exported_path))
            exported = json.loads(exported_path.read_text(encoding="utf-8"))
            assert "edge-fleet" in exported["routing"]["exclude_repos"]
            assert "gitea_token" not in json.dumps(exported).lower()
            assert "voice_shared_key" not in json.dumps(exported).lower()

            page.click("#settings-reset-btn")
            assert "Confirm" in page.inner_text("#settings-reset-btn")
            page.click("#settings-reset-btn")
            page.wait_for_function("() => !document.getElementById('settings-dialog').open")
            page.wait_for_selector('[data-select-key="rounak/edge-fleet#5"]')
            assert page.locator('[data-hm-repo="edge-fleet"]').count() > 0

            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert console_errors == [], f"Desktop console errors: {console_errors}"
            assert page_errors == [], f"Desktop page errors: {page_errors}"

        # Mobile 390x844
        with tracked_page_factory(chromium_browser, width=390, height=844) as (mpage, m_console, m_errors):
            mpage.goto(base_url, wait_until="networkidle")
            mpage.wait_for_selector("#settings-btn")
            mpage.click("#settings-btn")
            mpage.wait_for_selector("#settings-dialog[open]")
            dialog_fit_js = (
                "document.getElementById('settings-dialog').scrollWidth "
                "<= document.getElementById('settings-dialog').clientWidth + 1"
            )
            for tab_name in ["routing", "workflow", "voice", "appearance", "auth"]:
                mpage.click(f'[data-settings-tab="{tab_name}"]')
                assert mpage.evaluate(
                    "document.documentElement.scrollWidth <= window.innerWidth"
                ), f"Page overflow on tab {tab_name}"
                assert mpage.evaluate(dialog_fit_js), f"Dialog overflow on tab {tab_name}"
            mpage.click("#settings-close-btn")
            mpage.wait_for_function("() => !document.getElementById('settings-dialog').open")

            assert m_console == [], f"Mobile console errors: {m_console}"
            assert m_errors == [], f"Mobile page errors: {m_errors}"


def test_playwright_custom_type_reload_dynamic_monitor_and_settings_race(
    make_test_config: Callable[..., Path],
    run_local_server: Callable[[FastAPI], AbstractContextManager[str]],
    chromium_browser: Any,
    tracked_page_factory: Callable[..., AbstractContextManager[tuple[Any, list[str], list[str]]]],
) -> None:
    """Chromium E2E at 1440x900 and 390x844: custom ?type= reload, dynamic Monitor, and Settings race."""
    cfg_path = make_test_config(auth_mode="token")
    cfg = load_app_config(cfg_path)
    cfg["auth"].pop("session_db_path", None)
    cfg["routing"]["type_labels"] = ["bug", "feature", "new-idea", "chore"]
    cfg["routing"]["triage_labels"] = ["inbox", "reviewing", "blocked"]
    cfg["routing"]["dictation_core_url"] = "http://198.51.100.42:8790"
    cfg["behavior"]["default_triage_label"] = "inbox"
    cfg["behavior"]["stale_hours"] = {"inbox": 12}
    save_app_config(cfg, config_path=cfg_path, preserve_session_db_path=True)

    sample_repos = [
        {
            "full_name": "rounak/Ticket-Tracker",
            "name": "Ticket-Tracker",
            "owner": {"login": "rounak"},
            "has_issues": True,
            "open_issues_count": 2,
        },
    ]
    sample_issues = [
        {
            "number": 10,
            "title": "Rotate backup encryption key",
            "body": "Quarterly maintenance chore.",
            "created_at": "2026-12-01T00:00:00Z",
            "updated_at": "2026-12-01T00:00:00Z",
            "html_url": "https://gitea.example.test/rounak/Ticket-Tracker/issues/10",
            "user": {"login": "rounak"},
            "repository": {"full_name": "rounak/Ticket-Tracker", "name": "Ticket-Tracker"},
            "labels": [{"id": 1, "name": "chore"}, {"id": 2, "name": "inbox"}],
        },
        {
            "number": 11,
            "title": "Fix dropdown alignment",
            "body": "Minor bug.",
            "created_at": "2026-12-19T00:00:00Z",
            "updated_at": "2026-12-19T00:00:00Z",
            "html_url": "https://gitea.example.test/rounak/Ticket-Tracker/issues/11",
            "user": {"login": "rounak"},
            "repository": {"full_name": "rounak/Ticket-Tracker", "name": "Ticket-Tracker"},
            "labels": [{"id": 3, "name": "bug"}, {"id": 4, "name": "reviewing"}],
        },
    ]

    def gitea_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/user/repos":
            return httpx.Response(200, json=sample_repos)
        if request.url.path == "/api/v1/repos/issues/search":
            return httpx.Response(200, json=sample_issues)
        if request.url.path == "/api/v1/version":
            return httpx.Response(200, json={"version": "1.22.0"})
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

    with run_local_server(app) as base_url:
        # Desktop 1440x900
        with tracked_page_factory(chromium_browser, width=1440, height=900) as (page, console_errors, page_errors):
            page.goto(f"{base_url}/?type=chore", wait_until="networkidle")
            page.wait_for_selector('[data-select-key="rounak/Ticket-Tracker#10"]')
            assert parse_qs(urlparse(page.url).query).get("type") == ["chore"]
            assert page.input_value("#type-filter") == "chore"
            assert page.locator('[data-select-key="rounak/Ticket-Tracker#11"]').count() == 0

            page.reload(wait_until="networkidle")
            page.wait_for_selector('[data-select-key="rounak/Ticket-Tracker#10"]')
            assert parse_qs(urlparse(page.url).query).get("type") == ["chore"]
            assert page.input_value("#type-filter") == "chore"
            assert page.locator('[data-select-key="rounak/Ticket-Tracker#11"]').count() == 0

            # Dynamic Monitor strip derives KPI tiles and stale subtitle from config
            assert page.locator('[data-kpi-id="inbox"]').count() == 1
            assert page.locator('[data-kpi-id="reviewing"]').count() == 1
            assert page.locator('[data-kpi-id="blocked"]').count() == 1
            assert page.locator('[data-kpi-id="needs-triage"]').count() == 0
            stale_tile_text = page.locator('[data-kpi-id="stale"]').inner_text()
            assert ">12h inbox" in stale_tile_text
            assert "48h" not in stale_tile_text
            assert "72h" not in stale_tile_text

            # Delayed diagnostics must not overwrite a user's edit to dictation URL
            page.evaluate(
                """() => {
                    const origFetch = window.fetch.bind(window);
                    window.__diagGate = new Promise(resolve => { window.__releaseDiag = resolve; });
                    window.fetch = async (input, init) => {
                        const url = typeof input === "string" ? input : (input && input.url) || "";
                        if (url.includes("/api/settings/diagnostics")) {
                            await window.__diagGate;
                        }
                        return origFetch(input, init);
                    };
                }"""
            )
            page.click("#settings-btn")
            page.wait_for_selector("#settings-dialog[open]")
            assert page.is_disabled("#settings-save-btn")
            page.click('[data-settings-tab="voice"]')
            page.fill("#cfg-dictation-url", "http://198.51.100.99:8790")
            page.evaluate("window.__releaseDiag()")
            page.wait_for_function("() => !document.getElementById('settings-save-btn').disabled")
            assert page.input_value("#cfg-dictation-url") == "http://198.51.100.99:8790"

            page.click("#settings-close-btn")
            page.wait_for_selector("#settings-unsaved-bar:not([hidden])")
            page.click("#settings-discard-btn")
            page.wait_for_function("() => !document.getElementById('settings-dialog').open")

            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert console_errors == [], f"Desktop console errors: {console_errors}"
            assert page_errors == [], f"Desktop page errors: {page_errors}"

        # Mobile 390x844
        with tracked_page_factory(chromium_browser, width=390, height=844) as (mpage, m_console, m_errors):
            mpage.goto(f"{base_url}/?type=chore", wait_until="networkidle")
            mpage.wait_for_selector('[data-select-key="rounak/Ticket-Tracker#10"]')
            mpage.reload(wait_until="networkidle")
            mpage.wait_for_selector('[data-select-key="rounak/Ticket-Tracker#10"]')
            assert parse_qs(urlparse(mpage.url).query).get("type") == ["chore"]
            assert mpage.input_value("#type-filter") == "chore"
            assert mpage.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert m_console == [], f"Mobile console errors: {m_console}"
            assert m_errors == [], f"Mobile page errors: {m_errors}"


def test_playwright_compose_draft_and_fullscreen_persist_across_reload(
    make_test_config: Callable[..., Path],
    run_local_server: Callable[[FastAPI], AbstractContextManager[str]],
    chromium_browser: Any,
    tracked_page_factory: Callable[..., AbstractContextManager[tuple[Any, list[str], list[str]]]],
) -> None:
    """Chromium E2E: Compose draft fields (type, repo, triage, title, description) and fullscreen survive reload."""
    cfg_path = make_test_config(auth_mode="token")
    sample_repos = [
        {
            "full_name": "rounak/continuum",
            "name": "continuum",
            "owner": {"login": "rounak"},
            "has_issues": True,
            "open_issues_count": 0,
        },
        {
            "full_name": "rounak/edge-fleet",
            "name": "edge-fleet",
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
            "number": 16,
            "title": "How is the direction spec approved and recorded?",
            "body": "Direction spec notes.",
            "created_at": "2026-12-01T00:00:00Z",
            "updated_at": "2026-12-02T00:00:00Z",
            "html_url": "https://gitea.example.test/rounak/edge-fleet/issues/16",
            "user": {"login": "rounak"},
            "repository": {"full_name": "rounak/edge-fleet", "name": "edge-fleet"},
            "labels": [{"id": 1, "name": "feature"}, {"id": 2, "name": "needs-triage"}],
        },
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/user/repos":
            return httpx.Response(200, json=sample_repos)
        if request.url.path == "/api/v1/repos/issues/search":
            return httpx.Response(200, json=sample_issues)
        raise AssertionError(f"Unexpected call: {request.method} {request.url}")

    app = create_app(
        config_path=cfg_path,
        secrets_override=RuntimeSecrets(gitea_token="tok", voice_shared_key=None),
        gitea_client=GiteaClient(
            "https://gitea.example.test",
            "tok",
            client=httpx.Client(transport=httpx.MockTransport(handler)),
        ),
    )

    with run_local_server(app) as base_url:
        with tracked_page_factory(chromium_browser, width=1440, height=900) as (page, console_errors, page_errors):
            page.goto(base_url, wait_until="networkidle")
            page.wait_for_selector('[data-select-key="rounak/edge-fleet#16"]')

            # Filter to edge-fleet, open Compose, switch to New Idea, type Title + Description, go Full screen
            page.select_option("#repo-filter", "edge-fleet")
            page.click("#tab-compose")
            page.click('#compose-type-group [data-type="new-idea"]')
            page.select_option("#compose-triage", "ready-for-agent")
            page.fill("#compose-title", "Draft survives browser refresh")
            page.fill("#compose-notes", "## Context\n- Keeps **Markdown** draft after F5")
            page.click("#compose-fullscreen-btn")

            qs = parse_qs(urlparse(page.url).query)
            assert qs.get("mode") == ["compose"]
            assert qs.get("repo") == ["edge-fleet"]
            assert qs.get("full") == ["1"]

            # Reload browser and confirm every draft field + fullscreen state survives
            page.reload(wait_until="networkidle")
            page.wait_for_selector("#composer-view:not([hidden])")
            assert page.get_attribute('#compose-type-group [data-type="new-idea"]', "aria-pressed") == "true"
            assert page.input_value("#compose-repo") == "software-factory"
            assert page.input_value("#compose-triage") == "ready-for-agent"
            assert page.input_value("#compose-title") == "Draft survives browser refresh"
            assert page.input_value("#compose-notes") == "## Context\n- Keeps **Markdown** draft after F5"
            assert page.locator("#draft-status-label").inner_text() == "Draft preserved"
            assert page.locator(".detail-panel.is-compose-fullscreen").count() == 1

            # Discard draft clears localStorage and defaults next draft repo to active filter (edge-fleet)
            page.click("#discard-draft-btn")
            page.wait_for_selector("#inspector-view:not([hidden])")
            page.reload(wait_until="networkidle")
            page.click("#tab-compose")
            assert page.input_value("#compose-title") == ""
            assert page.input_value("#compose-notes") == ""
            assert page.input_value("#compose-repo") == "edge-fleet"
            assert page.get_attribute('#compose-type-group [data-type="bug"]', "aria-pressed") == "true"

            assert console_errors == [], f"Console errors: {console_errors}"
            assert page_errors == [], f"Page errors: {page_errors}"
