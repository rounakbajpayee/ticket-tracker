"""Load, validate, overlay, and atomically persist non-secret config.json and runtime secrets."""

from __future__ import annotations

import ipaddress
import json
import os
import re
import tempfile
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PACKAGE_ROOT / "config.json"
DEFAULT_GITEA_TOKEN_FILE = Path.home() / ".config" / "gitea" / "agent-token"
DEFAULT_VOICE_KEY_FILE = Path.home() / ".voice_system" / "shared.key"
DEFAULT_SESSION_DB_PATH = Path.home() / ".config" / "ticket-tracker" / "sessions.db"

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_FORBIDDEN_SECRET_KEYS = frozenset(
    {
        "gitea_oauth_client_id",
        "gitea_oauth_client_secret",
        "session_encryption_key",
        "voice_shared_key",
        "gitea_token",
        "client_secret",
        "token",
    }
)


def validate_http_url(value: str, *, field_name: str = "url") -> str:
    """Validate an http(s) base URL with no query, fragment, userinfo, control chars, or link-local host."""
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty")
    if any(ch.isspace() or ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F for ch in cleaned):
        raise ValueError(f"{field_name} must not contain whitespace or control characters")
    if "?" in cleaned or "#" in cleaned:
        raise ValueError(f"{field_name} must not contain query strings or fragments")
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError(f"{field_name} must use http:// or https://")
    if parsed.query or parsed.fragment:
        raise ValueError(f"{field_name} must not contain query strings or fragments")
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise ValueError(f"{field_name} must not contain userinfo")
    if not parsed.netloc or not parsed.hostname:
        raise ValueError(f"{field_name} must include a valid host")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ValueError(f"{field_name} contains an invalid port") from exc
    host_candidate = parsed.hostname.split("%", 1)[0]
    lower_host = host_candidate.lower()
    if lower_host.startswith("0x") or re.fullmatch(r"\d+", lower_host):
        raise ValueError(f"{field_name} must not use non-standard numeric IP encodings")
    octets = lower_host.split(".")
    if len(octets) == 4 and all(part.isdigit() for part in octets):
        if any(len(part) > 1 and part.startswith("0") for part in octets):
            raise ValueError(f"{field_name} must not use octal IP encodings")
    elif len(octets) < 4 and all(part.isdigit() or part.startswith("0x") for part in octets):
        raise ValueError(f"{field_name} must not use non-standard numeric IP encodings")
    try:
        ip = ipaddress.ip_address(host_candidate)
    except ValueError:
        ip = None
    if ip is not None:
        mapped = getattr(ip, "ipv4_mapped", None)
        if ip.is_link_local or (mapped is not None and mapped.is_link_local):
            raise ValueError(f"{field_name} must not target link-local or cloud metadata hosts")
    return cleaned.rstrip("/")


def _reject_bool_value(value: Any, *, message: str = "Boolean is not a valid integer") -> Any:
    if isinstance(value, bool):
        raise ValueError(message)
    return value


def _clean_hex(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("Color token must be a #RRGGBB hex string")
    cleaned = value.strip()
    if not _HEX_COLOR_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid hex color {value!r}; expected #RRGGBB")
    return cleaned.lower()


def _clean_str_list(values: list[str], *, allow_empty: bool = True, field_name: str = "list") -> list[str]:
    if not isinstance(values, list):
        raise ValueError(f"{field_name} must be a list of strings")
    out: list[str] = []
    seen: set[str] = set()
    for item in values:
        if not isinstance(item, str):
            raise ValueError(f"{field_name} items must be strings")
        cleaned = item.strip()
        if not cleaned:
            continue
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            out.append(cleaned)
    if not allow_empty and not out:
        raise ValueError(f"{field_name} must contain at least one item")
    return out


class BrandingConfigModel(BaseModel):
    """Non-secret branding and theme default settings."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(default="Ticket Tracker", min_length=1, max_length=60)
    subtitle: str = Field(default="Gitea", max_length=60)
    default_theme: Literal["light", "dark"] = "light"

    @field_validator("title")
    @classmethod
    def _validate_title(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned or len(cleaned) > 60:
            raise ValueError("title must be 1..60 characters")
        return cleaned

    @field_validator("subtitle")
    @classmethod
    def _validate_subtitle(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) > 60:
            raise ValueError("subtitle must be 0..60 characters")
        return cleaned


class TypographyConfigModel(BaseModel):
    """Font families, base size, density, and corner radius."""

    model_config = ConfigDict(extra="forbid")

    font_sans: str = Field(default="Figtree", min_length=1, max_length=120)
    font_mono: str = Field(
        default="ui-monospace, SFMono-Regular, Menlo, monospace",
        min_length=1,
        max_length=200,
    )
    base_font_size_px: int = Field(default=14, ge=12, le=18)
    density: Literal["compact", "comfortable"] = "compact"
    radius_px: int = Field(default=10, ge=0, le=20)

    @field_validator("font_sans", "font_mono")
    @classmethod
    def _validate_font(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("font family must not be blank")
        if any(ch in cleaned for ch in (";", "{", "}", "<", ">", '"', "'", "\\", "(", ")")):
            raise ValueError("font family contains disallowed characters")
        return cleaned

    @field_validator("base_font_size_px", "radius_px", mode="before")
    @classmethod
    def _reject_bool_int(cls, v: Any) -> Any:
        return _reject_bool_value(v)


class PaletteTokensModel(BaseModel):
    """Ten validated #RRGGBB theme tokens."""

    model_config = ConfigDict(extra="forbid")

    page: str
    card: str
    soft: str
    ink: str
    ink2: str
    muted: str
    accent: str
    down: str
    warn: str
    live: str

    @field_validator(
        "page", "card", "soft", "ink", "ink2", "muted", "accent", "down", "warn", "live"
    )
    @classmethod
    def _validate_hex(cls, v: str) -> str:
        return _clean_hex(v)


class PalettesConfigModel(BaseModel):
    """Light and dark color palettes."""

    model_config = ConfigDict(extra="forbid")

    light: PaletteTokensModel = Field(
        default_factory=lambda: PaletteTokensModel(
            page="#f8f8f6",
            card="#ffffff",
            soft="#f1f1ef",
            ink="#17171a",
            ink2="#48484d",
            muted="#5f5f66",
            accent="#3e63dd",
            down="#c9333a",
            warn="#c98a00",
            live="#12a150",
        )
    )
    dark: PaletteTokensModel = Field(
        default_factory=lambda: PaletteTokensModel(
            page="#0b0b0d",
            card="#141417",
            soft="#1c1c20",
            ink="#f3f3f5",
            ink2="#c4c4ca",
            muted="#94949d",
            accent="#7b96ff",
            down="#ff757a",
            warn="#f6b100",
            live="#34c48b",
        )
    )


class MonitorDefaultOpenModel(BaseModel):
    """Default expanded state of the monitor strip on desktop and mobile."""

    model_config = ConfigDict(extra="forbid")

    desktop: bool = True
    mobile: bool = False


class BehaviorConfigModel(BaseModel):
    """Workflow, queue, refresh, stale thresholds, and voice behavior."""

    model_config = ConfigDict(extra="forbid")

    monitor_default_open: MonitorDefaultOpenModel = Field(
        default_factory=MonitorDefaultOpenModel
    )
    stale_hours: dict[str, int] = Field(
        default_factory=lambda: {"needs-triage": 48, "needs-info": 72}
    )
    default_sort: Literal["stale_first", "newest", "oldest", "updated"] = "stale_first"
    default_repo_filter: str = Field(default="all", max_length=120)
    auto_refresh_seconds: Literal[0, 30, 60, 300] = 0
    default_ticket_type: str = Field(default="bug", min_length=1, max_length=64)
    default_triage_label: str = Field(default="needs-triage", min_length=1, max_length=64)
    compose_default_fullscreen: bool = True
    enable_duplicate_warning: bool = True
    voice_provider: Literal["dictation_core", "web_speech", "disabled"] = "web_speech"
    enable_voice: bool = True

    @field_validator("auto_refresh_seconds", mode="before")
    @classmethod
    def _reject_bool_refresh(cls, v: Any) -> Any:
        return _reject_bool_value(v, message="auto_refresh_seconds must be 0, 30, 60, or 300")

    @field_validator("default_repo_filter")
    @classmethod
    def _validate_default_repo_filter(cls, v: str) -> str:
        cleaned = v.strip()
        return cleaned or "all"

    @field_validator("default_ticket_type", "default_triage_label")
    @classmethod
    def _validate_non_blank(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("value must not be blank")
        return cleaned

    @field_validator("stale_hours", mode="before")
    @classmethod
    def _validate_stale_hours(cls, v: Any) -> dict[str, int]:
        if not isinstance(v, dict):
            raise ValueError("stale_hours must be an object mapping stage to hours")
        out: dict[str, int] = {}
        for key, raw_val in v.items():
            if not isinstance(key, str) or not key.strip():
                raise ValueError("stale_hours keys must be non-empty stage names")
            clean_key = key.strip()
            if clean_key.lower() in _FORBIDDEN_SECRET_KEYS:
                raise ValueError(f"Disallowed key in stale_hours: {clean_key}")
            if isinstance(raw_val, bool) or not isinstance(raw_val, int):
                raise ValueError(f"stale_hours[{clean_key!r}] must be an integer between 1 and 8760")
            if raw_val < 1 or raw_val > 8760:
                raise ValueError(f"stale_hours[{clean_key!r}] must be between 1 and 8760")
            out[clean_key] = raw_val
        return out

    @model_validator(mode="after")
    def _sync_voice_flags(self) -> BehaviorConfigModel:
        self.enable_voice = self.voice_provider != "disabled"
        return self


class AuthConfigModel(BaseModel):
    """Non-secret OAuth/auth metadata."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["oauth", "token"] = "oauth"
    provider: Literal["gitea"] = "gitea"
    scopes: list[str] = Field(
        default_factory=lambda: ["read:user", "read:repository", "write:issue"]
    )
    session_ttl_hours: int = Field(default=168, ge=1, le=720)

    @field_validator("session_ttl_hours", mode="before")
    @classmethod
    def _reject_bool_ttl(cls, v: Any) -> Any:
        return _reject_bool_value(
            v, message="session_ttl_hours must be an integer between 1 and 720"
        )

    @field_validator("scopes")
    @classmethod
    def _validate_scopes(cls, v: list[str]) -> list[str]:
        return _clean_str_list(v, allow_empty=False, field_name="scopes")


class RoutingConfigModel(BaseModel):
    """Forge routing, repo visibility, label catalogs, and dictation endpoint."""

    model_config = ConfigDict(extra="forbid")

    gitea_url: str = "https://gitea.example.com"
    owner: str = Field(default="auto", min_length=1, max_length=100)
    repo_discovery: Literal["auto", "manual"] = "auto"
    repo_visibility_mode: Literal["denylist", "allowlist"] = "denylist"
    exclude_repos: list[str] = Field(default_factory=list)
    include_repos: list[str] = Field(default_factory=list)
    new_idea_repo: str = Field(default="ideas", min_length=1, max_length=120)
    type_labels: list[str] = Field(default_factory=lambda: ["bug", "feature", "new-idea"])
    triage_labels: list[str] = Field(
        default_factory=lambda: [
            "needs-triage",
            "needs-info",
            "ready-for-agent",
            "ready-for-human",
            "wontfix",
        ]
    )
    dictation_core_url: str = "http://127.0.0.1:8790"

    @field_validator("gitea_url")
    @classmethod
    def _validate_gitea_url(cls, v: str) -> str:
        return validate_http_url(v, field_name="gitea_url")

    @field_validator("dictation_core_url")
    @classmethod
    def _validate_dictation_url(cls, v: str) -> str:
        return validate_http_url(v, field_name="dictation_core_url")

    @field_validator("owner", "new_idea_repo")
    @classmethod
    def _validate_identifier(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("value must not be blank")
        return cleaned

    @field_validator("exclude_repos", "include_repos")
    @classmethod
    def _validate_repo_lists(cls, v: list[str]) -> list[str]:
        return _clean_str_list(v, allow_empty=True, field_name="repo list")

    @field_validator("type_labels")
    @classmethod
    def _validate_type_labels(cls, v: list[str]) -> list[str]:
        return _clean_str_list(v, allow_empty=False, field_name="type_labels")

    @field_validator("triage_labels")
    @classmethod
    def _validate_triage_labels(cls, v: list[str]) -> list[str]:
        return _clean_str_list(v, allow_empty=False, field_name="triage_labels")


class AppConfigModel(BaseModel):
    """Complete 1:1 validated non-secret config.json schema."""

    model_config = ConfigDict(extra="forbid")

    branding: BrandingConfigModel = Field(default_factory=BrandingConfigModel)
    typography: TypographyConfigModel = Field(default_factory=TypographyConfigModel)
    palettes: PalettesConfigModel = Field(default_factory=PalettesConfigModel)
    behavior: BehaviorConfigModel = Field(default_factory=BehaviorConfigModel)
    auth: AuthConfigModel = Field(default_factory=AuthConfigModel)
    routing: RoutingConfigModel = Field(default_factory=RoutingConfigModel)

    @model_validator(mode="after")
    def _validate_cross_section_refs(self) -> AppConfigModel:
        if self.behavior.default_ticket_type not in self.routing.type_labels:
            raise ValueError(
                f"behavior.default_ticket_type ({self.behavior.default_ticket_type!r}) "
                f"must exist in routing.type_labels"
            )
        if self.behavior.default_triage_label not in self.routing.triage_labels:
            raise ValueError(
                f"behavior.default_triage_label ({self.behavior.default_triage_label!r}) "
                f"must exist in routing.triage_labels"
            )
        return self


@dataclass(frozen=True)
class RuntimeSecrets:
    """Secrets loaded strictly from env vars or out-of-repo files."""

    gitea_token: str = ""
    voice_shared_key: bytes = b""
    oauth_client_id: str = ""
    oauth_client_secret: str = ""
    session_encryption_key: str = ""


_REPLACE_DICT_PATHS = frozenset({("behavior", "stale_hours")})


def _deep_merge(
    base: dict[str, Any],
    override: dict[str, Any],
    *,
    _path: tuple[str, ...] = (),
) -> dict[str, Any]:
    merged = deepcopy(base)
    for key, val in override.items():
        next_path = (*_path, key)
        if (
            isinstance(val, dict)
            and isinstance(merged.get(key), dict)
            and next_path not in _REPLACE_DICT_PATHS
        ):
            merged[key] = _deep_merge(merged[key], val, _path=next_path)
        else:
            merged[key] = deepcopy(val)
    return merged


def _read_json_dict(path: Path) -> dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError(f"Config must be a JSON object: {path}")
    return raw


def _default_packaged_config() -> dict[str, Any]:
    if DEFAULT_CONFIG_PATH.exists():
        raw = _read_json_dict(DEFAULT_CONFIG_PATH)
    else:
        raw = {}
    return AppConfigModel.model_validate(raw).model_dump()


def resolve_config_path(config_path: Path | str | None = None) -> Path:
    """Return the base config.json path."""
    if config_path is not None:
        return Path(config_path).resolve()
    env_path = os.environ.get("TICKET_TRACKER_CONFIG", "").strip()
    if env_path:
        return Path(env_path).resolve()
    return DEFAULT_CONFIG_PATH


def resolve_config_override_path(config_path: Path | str | None = None) -> Path | None:
    """Return the writable config override path when running without an explicit config_path."""
    if config_path is not None:
        return None
    override_env = os.environ.get("TICKET_TRACKER_CONFIG_OVERRIDE", "").strip()
    if override_env:
        return Path(override_env).resolve()
    return None


def resolve_writable_config_path(config_path: Path | str | None = None) -> Path:
    """Return the path that save_app_config writes to."""
    override = resolve_config_override_path(config_path)
    if override is not None:
        return override
    return resolve_config_path(config_path)


def is_config_override_active(config_path: Path | str | None = None) -> bool:
    """Return True when TICKET_TRACKER_CONFIG_OVERRIDE is configured and exists on disk."""
    override = resolve_config_override_path(config_path)
    return bool(override is not None and override.exists())


def resolve_session_db_path(config: dict[str, Any]) -> Path:
    """Return the SQLite path for encrypted OAuth sessions."""
    env_db = os.environ.get("TICKET_TRACKER_SESSION_DB", "").strip()
    if env_db:
        return Path(env_db).resolve()
    cfg_db = str(config.get("auth", {}).get("session_db_path", "")).strip()
    if cfg_db:
        return Path(cfg_db).expanduser().resolve()
    return DEFAULT_SESSION_DB_PATH


def _migrate_legacy_fields(merged: dict[str, Any], raw_overlay: dict[str, Any]) -> None:
    """Keep legacy configs with enable_voice=false (and no voice_provider) backward compatible."""
    raw_behavior = raw_overlay.get("behavior")
    if isinstance(raw_behavior, dict):
        if "voice_provider" not in raw_behavior and raw_behavior.get("enable_voice") is False:
            merged.setdefault("behavior", {})["voice_provider"] = "disabled"


def load_app_config(config_path: Path | str | None = None) -> dict[str, Any]:
    """Load, deep-merge with defaults/override, and validate non-secret config.json fields."""
    defaults = _default_packaged_config()
    base_path = resolve_config_path(config_path)
    base_raw = _read_json_dict(base_path) if base_path.exists() else {}
    merged = _deep_merge(defaults, base_raw)
    _migrate_legacy_fields(merged, base_raw)

    override_path = resolve_config_override_path(config_path)
    if override_path is not None and override_path.exists():
        override_raw = _read_json_dict(override_path)
        merged = _deep_merge(merged, override_raw)
        _migrate_legacy_fields(merged, override_raw)

    # Preserve internal auth.session_db_path if present in on-disk config (never exposed to clients)
    session_db_path = ""
    if isinstance(merged.get("auth"), dict):
        session_db_path = str(merged["auth"].pop("session_db_path", "") or "").strip()

    validated = AppConfigModel.model_validate(merged).model_dump()
    if session_db_path:
        validated["auth"]["session_db_path"] = session_db_path
    return validated


def _atomic_write_json(target: Path, data: dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _read_existing_session_db(target: Path, *, preserve: bool) -> str:
    if not preserve or not target.exists():
        return ""
    try:
        existing = _read_json_dict(target)
        return str(existing.get("auth", {}).get("session_db_path", "") or "").strip()
    except Exception:
        return ""


def save_app_config(
    payload: dict[str, Any] | AppConfigModel,
    *,
    config_path: Path | str | None = None,
    preserve_session_db_path: bool = False,
) -> dict[str, Any]:
    """Validate via AppConfigModel and atomically write config to the writable target path."""
    model = (
        payload
        if isinstance(payload, AppConfigModel)
        else AppConfigModel.model_validate(payload)
    )
    target = resolve_writable_config_path(config_path)
    existing_session_db = _read_existing_session_db(target, preserve=preserve_session_db_path)

    data = model.model_dump()
    if existing_session_db:
        data["auth"]["session_db_path"] = existing_session_db

    _atomic_write_json(target, data)
    return data


def reset_app_config(
    *,
    config_path: Path | str | None = None,
    preserve_auth_mode: str | None = None,
    preserve_session_db_path: bool = False,
) -> dict[str, Any]:
    """Delete the override file (if configured) or restore packaged defaults to explicit config_path."""
    override_path = resolve_config_override_path(config_path)
    if override_path is not None:
        if override_path.exists():
            override_path.unlink()
        return load_app_config(config_path)

    target = resolve_config_path(config_path)
    existing_session_db = _read_existing_session_db(target, preserve=preserve_session_db_path)

    defaults = _default_packaged_config()
    if preserve_auth_mode in ("oauth", "token"):
        defaults["auth"]["mode"] = preserve_auth_mode
    validated = AppConfigModel.model_validate(defaults).model_dump()
    if existing_session_db:
        validated["auth"]["session_db_path"] = existing_session_db
    _atomic_write_json(target, validated)
    return validated


def public_client_config(config: dict[str, Any]) -> dict[str, Any]:
    """Return the safe public slice of config.json for the browser (no secrets, no internal IPs)."""
    routing = config.get("routing", {})
    auth = config.get("auth", {})
    return {
        "branding": deepcopy(config.get("branding", {})),
        "typography": deepcopy(config.get("typography", {})),
        "palettes": deepcopy(config.get("palettes", {})),
        "behavior": deepcopy(config.get("behavior", {})),
        "auth": {
            "mode": auth.get("mode", "oauth"),
            "provider": auth.get("provider", "gitea"),
            "scopes": list(auth.get("scopes", [])),
            "session_ttl_hours": int(auth.get("session_ttl_hours", 168)),
        },
        "routing": {
            "gitea_url": routing.get("gitea_url", ""),
            "owner": routing.get("owner", "auto"),
            "repo_discovery": routing.get("repo_discovery", "auto"),
            "repo_visibility_mode": routing.get("repo_visibility_mode", "denylist"),
            "exclude_repos": list(routing.get("exclude_repos", [])),
            "include_repos": list(routing.get("include_repos", [])),
            "new_idea_repo": routing.get("new_idea_repo", "ideas"),
            "type_labels": list(routing.get("type_labels", [])),
            "triage_labels": list(routing.get("triage_labels", [])),
        },
    }


def _decode_shared_key(raw: bytes) -> bytes:
    """Decode raw 32-byte key or 64-char hex key."""
    if len(raw) == 32:
        return raw
    stripped = raw.strip()
    if len(stripped) == 64:
        try:
            decoded = bytes.fromhex(stripped.decode("ascii"))
            if len(decoded) == 32:
                return decoded
        except ValueError:
            pass
    return raw


def _read_env_or_file(env_name: str, file_env_name: str) -> str:
    val = os.environ.get(env_name, "").strip()
    if val:
        return val
    file_path = os.environ.get(file_env_name, "").strip()
    if file_path and Path(file_path).exists():
        return Path(file_path).read_text(encoding="utf-8-sig").strip()
    return ""


def load_secrets() -> RuntimeSecrets:
    """Load runtime secrets from environment variables or out-of-repo files."""
    gitea_token = os.environ.get("GITEA_TOKEN", "").strip()
    if not gitea_token:
        token_file = Path(
            os.environ.get("GITEA_TOKEN_FILE", "").strip() or DEFAULT_GITEA_TOKEN_FILE
        )
        if token_file.exists():
            gitea_token = token_file.read_text(encoding="utf-8-sig").strip()

    voice_key_env = os.environ.get("VOICE_SHARED_KEY", "").strip()
    if voice_key_env:
        voice_shared_key = _decode_shared_key(voice_key_env.encode("utf-8"))
    else:
        voice_file = Path(
            os.environ.get("VOICE_SHARED_KEY_FILE", "").strip() or DEFAULT_VOICE_KEY_FILE
        )
        voice_shared_key = (
            _decode_shared_key(voice_file.read_bytes()) if voice_file.exists() else b""
        )

    oauth_client_id = (
        _read_env_or_file("GITEA_OAUTH_CLIENT_ID", "GITEA_OAUTH_CLIENT_ID_FILE")
        or _read_env_or_file("OAUTH_CLIENT_ID", "OAUTH_CLIENT_ID_FILE")
    )
    oauth_client_secret = (
        _read_env_or_file("GITEA_OAUTH_CLIENT_SECRET", "GITEA_OAUTH_CLIENT_SECRET_FILE")
        or _read_env_or_file("OAUTH_CLIENT_SECRET", "OAUTH_CLIENT_SECRET_FILE")
    )
    session_encryption_key = _read_env_or_file(
        "SESSION_ENCRYPTION_KEY", "SESSION_ENCRYPTION_KEY_FILE"
    )

    return RuntimeSecrets(
        gitea_token=gitea_token,
        voice_shared_key=voice_shared_key,
        oauth_client_id=oauth_client_id,
        oauth_client_secret=oauth_client_secret,
        session_encryption_key=session_encryption_key,
    )
