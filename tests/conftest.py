"""Shared pytest fixtures and helpers for Ticket Tracker tests."""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from fastapi import FastAPI

from ticket_tracker.auth import GiteaOAuthProvider


def write_test_config(tmp_path: Path, *, enable_voice: bool = True, auth_mode: str = "token") -> Path:
    """Write a complete non-secret test config.json pointing sessions to tmp_path."""
    cfg = {
        "branding": {"title": "Ticket Tracker", "subtitle": "Gitea", "default_theme": "light"},
        "typography": {
            "font_sans": "Figtree",
            "font_mono": "monospace",
            "base_font_size_px": 14,
            "density": "compact",
            "radius_px": 10,
        },
        "palettes": {
            "light": {"page": "#f8f8f6", "accent": "#3e63dd"},
            "dark": {"page": "#0b0b0d", "accent": "#7b96ff"},
        },
        "behavior": {
            "monitor_default_open": {"desktop": True, "mobile": False},
            "stale_hours": {"needs-triage": 48, "needs-info": 72},
            "default_sort": "stale_first",
            "enable_voice": enable_voice,
        },
        "auth": {
            "mode": auth_mode,
            "provider": "gitea",
            "scopes": ["read:user", "read:repository", "write:issue"],
            "session_ttl_hours": 168,
            "session_db_path": str(tmp_path / "sessions.db"),
        },
        "routing": {
            "gitea_url": "https://gitea.example.test",
            "owner": "auto",
            "repo_discovery": "auto",
            "exclude_repos": ["archived-demo"],
            "new_idea_repo": "software-factory",
            "triage_labels": [
                "needs-triage",
                "needs-info",
                "ready-for-agent",
                "ready-for-human",
                "wontfix",
            ],
            "dictation_core_url": "http://198.51.100.10:8790",
        },
    }
    path = tmp_path / "config.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    return path


@contextmanager
def local_uvicorn_server(app: FastAPI) -> Iterator[str]:
    """Run a FastAPI app on an ephemeral localhost port until /api/health responds 200."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 10.0
    while time.time() < deadline:
        try:
            if httpx.get(f"{base_url}/api/health", timeout=0.5).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)

    try:
        yield base_url
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)


@contextmanager
def open_tracked_page(
    browser: Any,
    *,
    width: int,
    height: int,
    accept_downloads: bool = False,
) -> Iterator[tuple[Any, list[str], list[str]]]:
    """Create a browser context and page capturing console errors and uncaught page errors."""
    ctx = browser.new_context(viewport={"width": width, "height": height}, accept_downloads=accept_downloads)
    page = ctx.new_page()
    console_errors: list[str] = []
    page_errors: list[str] = []
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    try:
        yield page, console_errors, page_errors
    finally:
        ctx.close()


@pytest.fixture
def make_test_config(tmp_path: Path) -> Callable[..., Path]:
    """Factory fixture returning a helper to write test config.json files."""

    def _factory(*, enable_voice: bool = True, auth_mode: str = "token", subdir: str = "") -> Path:
        target_dir = tmp_path / subdir if subdir else tmp_path
        target_dir.mkdir(parents=True, exist_ok=True)
        return write_test_config(target_dir, enable_voice=enable_voice, auth_mode=auth_mode)

    return _factory


@pytest.fixture
def make_oauth_provider() -> Callable[..., GiteaOAuthProvider]:
    """Factory fixture building a GiteaOAuthProvider backed by a MockTransport handler."""

    def _factory(
        handler: Callable[[httpx.Request], httpx.Response],
        *,
        client_id: str = "cid-123",
        client_secret: str = "csec-456",
        base_url: str = "https://gitea.example.test",
    ) -> GiteaOAuthProvider:
        return GiteaOAuthProvider(
            base_url=base_url,
            client_id=client_id,
            client_secret=client_secret,
            client=httpx.Client(transport=httpx.MockTransport(handler)),
        )

    return _factory


@pytest.fixture
def run_local_server() -> Callable[[FastAPI], AbstractContextManager[str]]:
    """Return the local_uvicorn_server context manager for Playwright tests."""
    return local_uvicorn_server


@pytest.fixture
def tracked_page_factory() -> Callable[..., AbstractContextManager[tuple[Any, list[str], list[str]]]]:
    """Return the open_tracked_page context manager for Playwright tests."""
    return open_tracked_page


@pytest.fixture
def chromium_browser() -> Iterator[Any]:
    """Launch headless Chromium via Playwright, skipping if Playwright or Chromium is unavailable."""
    pw_sync = pytest.importorskip("playwright.sync_api")
    with pw_sync.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(headless=True)
        except Exception as exc:  # pragma: no cover - environment without chromium binary
            pytest.skip(f"Chromium not launchable: {exc}")
        try:
            yield browser
        finally:
            browser.close()
