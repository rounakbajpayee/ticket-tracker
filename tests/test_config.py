"""Configuration schema, overlay merge, atomic save/reset, and URL validator tests."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic import ValidationError

from ticket_tracker.config import (
    AppConfigModel,
    load_app_config,
    public_client_config,
    reset_app_config,
    save_app_config,
    validate_http_url,
)


def test_default_config_uses_neutral_public_defaults() -> None:
    """Packaged config ships neutral public defaults and keeps the dictation URL out of the public client config."""
    cfg = load_app_config()
    routing = cfg["routing"]
    assert routing["repo_discovery"] == "auto"
    assert routing["dictation_core_url"] == "http://127.0.0.1:8790"
    assert "voice_core_urls" not in routing
    assert "192.168." not in json.dumps(cfg)

    pub = public_client_config(cfg)
    assert "dictation_core_url" not in pub["routing"]
    assert pub["branding"]["title"] == "Ticket Tracker"


def test_app_config_model_validates_all_sections_and_rejects_secrets() -> None:
    """AppConfigModel validates all sections, cross-field constraints, and forbids secrets."""
    base = load_app_config()
    model = AppConfigModel.model_validate(base)
    assert model.branding.title == "Ticket Tracker"
    assert model.routing.repo_visibility_mode == "denylist"
    assert model.routing.type_labels == ["bug", "feature", "new-idea"]
    assert model.behavior.default_ticket_type == "bug"
    assert model.behavior.default_triage_label == "needs-triage"
    assert model.behavior.voice_provider == "web_speech"
    assert model.behavior.enable_voice is True

    # voice_provider == "disabled" keeps enable_voice synced to False
    disabled_voice = json.loads(json.dumps(base))
    disabled_voice["behavior"]["voice_provider"] = "disabled"
    disabled_voice["behavior"]["enable_voice"] = True
    m_voice = AppConfigModel.model_validate(disabled_voice)
    assert m_voice.behavior.enable_voice is False

    # Bad hex rejected
    bad_hex = json.loads(json.dumps(base))
    bad_hex["palettes"]["light"]["accent"] = "not-a-hex"
    with pytest.raises(ValidationError):
        AppConfigModel.model_validate(bad_hex)

    # Bad URL scheme rejected
    for bad_url in ["file:///etc/passwd", "javascript:alert(1)", "", "http://"]:
        bad_dictation = json.loads(json.dumps(base))
        bad_dictation["routing"]["dictation_core_url"] = bad_url
        with pytest.raises(ValidationError):
            AppConfigModel.model_validate(bad_dictation)

    # Empty triage_labels rejected
    empty_triage = json.loads(json.dumps(base))
    empty_triage["routing"]["triage_labels"] = []
    with pytest.raises(ValidationError):
        AppConfigModel.model_validate(empty_triage)

    # Unknown default_ticket_type rejected
    bad_default_type = json.loads(json.dumps(base))
    bad_default_type["behavior"]["default_ticket_type"] = "chore"
    with pytest.raises(ValidationError):
        AppConfigModel.model_validate(bad_default_type)

    # Unknown default_triage_label rejected
    bad_default_triage = json.loads(json.dumps(base))
    bad_default_triage["behavior"]["default_triage_label"] = "unknown-stage"
    with pytest.raises(ValidationError):
        AppConfigModel.model_validate(bad_default_triage)

    # Secret keys strictly rejected at top-level and nested
    for secret_key in [
        "GITEA_OAUTH_CLIENT_ID",
        "GITEA_OAUTH_CLIENT_SECRET",
        "SESSION_ENCRYPTION_KEY",
        "VOICE_SHARED_KEY",
        "GITEA_TOKEN",
        "client_secret",
        "token",
    ]:
        with_secret_top = json.loads(json.dumps(base))
        with_secret_top[secret_key] = "super-secret"
        with pytest.raises(ValidationError):
            AppConfigModel.model_validate(with_secret_top)

        with_secret_auth = json.loads(json.dumps(base))
        with_secret_auth["auth"][secret_key] = "super-secret"
        with pytest.raises(ValidationError):
            AppConfigModel.model_validate(with_secret_auth)


def test_config_override_overlay_atomic_save_and_reset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TICKET_TRACKER_CONFIG_OVERRIDE merges on packaged config, saves atomically, and resets by unlinking."""
    override_path = tmp_path / "state" / "config.json"
    monkeypatch.setenv("TICKET_TRACKER_CONFIG_OVERRIDE", str(override_path))
    monkeypatch.delenv("TICKET_TRACKER_CONFIG", raising=False)

    initial = load_app_config()
    assert initial["branding"]["title"] == "Ticket Tracker"
    assert not override_path.exists()

    updated = json.loads(json.dumps(initial))
    updated["branding"]["title"] = "Ops Tracker"
    updated["routing"]["repo_visibility_mode"] = "allowlist"
    updated["routing"]["include_repos"] = ["edge-fleet"]
    saved = save_app_config(updated)
    assert override_path.exists()
    assert saved["branding"]["title"] == "Ops Tracker"

    reloaded = load_app_config()
    assert reloaded["branding"]["title"] == "Ops Tracker"
    assert reloaded["routing"]["repo_visibility_mode"] == "allowlist"
    assert reloaded["routing"]["include_repos"] == ["edge-fleet"]

    restored = reset_app_config()
    assert not override_path.exists()
    assert restored["branding"]["title"] == "Ticket Tracker"
    assert restored["routing"]["repo_visibility_mode"] == "denylist"


def test_deleted_stale_hours_stay_deleted_after_save_and_reload(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_test_config: Callable[..., Path],
) -> None:
    """Clearing behavior.stale_hours keys persists without _deep_merge resurrecting packaged defaults."""
    override_path = tmp_path / "override" / "config.json"
    monkeypatch.setenv("TICKET_TRACKER_CONFIG_OVERRIDE", str(override_path))
    monkeypatch.delenv("TICKET_TRACKER_CONFIG", raising=False)

    initial = load_app_config()
    assert initial["behavior"]["stale_hours"] == {"needs-triage": 48, "needs-info": 72}

    partial = json.loads(json.dumps(initial))
    partial["behavior"]["stale_hours"] = {"needs-triage": 24}
    save_app_config(partial)
    reloaded_partial = load_app_config()
    assert reloaded_partial["behavior"]["stale_hours"] == {"needs-triage": 24}

    cleared = json.loads(json.dumps(initial))
    cleared["behavior"]["stale_hours"] = {}
    save_app_config(cleared)
    reloaded_cleared = load_app_config()
    assert reloaded_cleared["behavior"]["stale_hours"] == {}

    monkeypatch.delenv("TICKET_TRACKER_CONFIG_OVERRIDE", raising=False)
    direct_path = make_test_config(subdir="direct")
    direct_cfg = load_app_config(direct_path)
    direct_cfg["auth"].pop("session_db_path", None)
    direct_cfg["behavior"]["stale_hours"] = {}
    save_app_config(direct_cfg, config_path=direct_path, preserve_session_db_path=True)
    reloaded_direct = load_app_config(direct_path)
    assert reloaded_direct["behavior"]["stale_hours"] == {}


def test_validate_http_url_rejects_ssrf_userinfo_query_fragment_and_control_chars() -> None:
    """validate_http_url accepts HTTP(S) base URLs and rejects SSRF, userinfo, query, fragment, and control chars."""
    assert validate_http_url("https://gitea.example.com/") == "https://gitea.example.com"
    assert validate_http_url("http://198.51.100.10:8790") == "http://198.51.100.10:8790"
    for bad_ip_url in [
        "http://2130706433:8790",
        "http://0x7f000001:8790",
        "http://0177.0.0.1:8790",
        "http://127.1:8790",
    ]:
        with pytest.raises(ValueError):
            validate_http_url(bad_ip_url)

    bad_urls = [
        "https://gitea.example.com?foo=bar",
        "https://gitea.example.com/?",
        "https://gitea.example.com#section",
        "https://gitea.example.com/#",
        "https://user@gitea.example.com",
        "https://user:pass@gitea.example.com",
        "http://169.254.169.254",
        "http://169.254.169.254/latest/meta-data",
        "http://169.254.0.1:8080",
        "http://[fe80::1]:8790",
        "http://[fe80::1%25eth0]:8790",
        "http://[::ffff:169.254.169.254]",
        "http://gitea.example.com/\x00evil",
        "http://gitea.example.com/\x1fevil",
        "http://gitea.example.com/\x7fevil",
        "http://gitea.example.com/\x85evil",
        "http://gitea.example.com:99999",
    ]
    for bad in bad_urls:
        with pytest.raises(ValueError, match="."):
            validate_http_url(bad, field_name="test_url")
