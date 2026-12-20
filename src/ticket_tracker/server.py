"""FastAPI server for Ticket Tracker with mandatory Gitea OAuth2 + encrypted sessions."""

from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from ticket_tracker.auth import (
    AuthError,
    EncryptedSessionStore,
    GiteaOAuthProvider,
    SessionRecord,
    make_pkce_pair,
    sanitize_next_path,
)
from ticket_tracker.config import (
    PACKAGE_ROOT,
    AppConfigModel,
    RuntimeSecrets,
    is_config_override_active,
    load_app_config,
    load_secrets,
    public_client_config,
    reset_app_config,
    resolve_session_db_path,
    resolve_writable_config_path,
    save_app_config,
    validate_http_url,
)
from ticket_tracker.dictation_client import DictationClient, DictationError
from ticket_tracker.gitea_client import GiteaClient, GiteaError

WEB_DIR = PACKAGE_ROOT / "web"
SESSION_COOKIE_NAME = "tt_session"
MAX_DICTATION_BYTES = 15 * 1024 * 1024
CSP_HEADER = (
    "default-src 'self'; "
    "img-src 'self' data:; "
    "font-src 'self' data:; "
    "style-src 'self' 'unsafe-inline'; "
    "script-src 'self' 'unsafe-inline'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "frame-ancestors 'none'"
)


class CreateIssueRequest(BaseModel):
    """Payload for POST /api/issues."""

    repo: str = ""
    type: str = Field(..., min_length=1, max_length=64)
    title: str = Field(..., min_length=1, max_length=240)
    description: str = ""
    triage: str = "needs-triage"


class UpdateTriageRequest(BaseModel):
    """Payload for POST /api/issues/{owner}/{repo}/{number}/triage."""

    triage: str = Field(..., min_length=1, max_length=64)


def _request_origin(request: Request) -> str:
    override = os.environ.get("TICKET_TRACKER_PUBLIC_URL", "").strip().rstrip("/")
    if override:
        return override
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    raw_host = request.headers.get("x-forwarded-host", request.headers.get("host", request.url.netloc))
    host = raw_host.split(",")[0].strip()
    return f"{proto}://{host}"


def _is_secure_request(request: Request) -> bool:
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip().lower()
    return proto == "https"


def create_app(
    *,
    config_path: Path | str | None = None,
    secrets_override: RuntimeSecrets | None = None,
    session_store: EncryptedSessionStore | None = None,
    oauth_provider: GiteaOAuthProvider | None = None,
    gitea_client: GiteaClient | None = None,
    dictation_client: DictationClient | None = None,
) -> FastAPI:
    """Build the FastAPI application with optional injected test dependencies."""
    app = FastAPI(title="Ticket Tracker", docs_url=None, redoc_url=None)
    secrets = secrets_override if secrets_override is not None else load_secrets()
    store_holder: dict[str, EncryptedSessionStore | None] = {"store": session_store}

    @app.middleware("http")
    async def security_and_csrf_middleware(request: Request, call_next: Any) -> Any:
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            fetch_site = request.headers.get("sec-fetch-site", "").strip().lower()
            if fetch_site == "cross-site":
                return JSONResponse(status_code=403, content={"detail": "Cross-site request blocked"})
            origin = request.headers.get("origin", "").strip().rstrip("/").lower()
            if origin:
                expected = _request_origin(request).rstrip("/").lower()
                if origin != expected:
                    return JSONResponse(status_code=403, content={"detail": "Origin mismatch"})
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Content-Security-Policy", CSP_HEADER)
        return response

    def _current_config() -> dict[str, Any]:
        return load_app_config(config_path)

    def _auth_mode(cfg: dict[str, Any]) -> str:
        return str(cfg.get("auth", {}).get("mode", "oauth")).strip().lower()

    def _get_store(cfg: dict[str, Any]) -> EncryptedSessionStore:
        store = store_holder["store"]
        if store is None:
            db_path = resolve_session_db_path(cfg)
            store = EncryptedSessionStore(db_path, secrets.session_encryption_key)
            store_holder["store"] = store
        return store

    def _get_oauth(cfg: dict[str, Any]) -> GiteaOAuthProvider:
        if oauth_provider is not None:
            return oauth_provider
        provider_name = str(cfg.get("auth", {}).get("provider", "gitea")).strip().lower()
        if provider_name != "gitea":
            raise AuthError(f"Unsupported OAuth provider: {provider_name}", status_code=501)
        return GiteaOAuthProvider(
            base_url=cfg["routing"]["gitea_url"],
            client_id=secrets.oauth_client_id,
            client_secret=secrets.oauth_client_secret,
            scopes=cfg["auth"].get("scopes"),
        )

    def _resolve_session(request: Request, cfg: dict[str, Any]) -> SessionRecord | None:
        if _auth_mode(cfg) != "oauth":
            return None
        sid = request.cookies.get(SESSION_COOKIE_NAME, "").strip()
        if not sid:
            return None
        try:
            store = _get_store(cfg)
        except AuthError:
            return None
        session = store.get_session(sid)
        if session is None:
            return None

        # Refresh access token silently if within 60 seconds of expiry
        now = int(time.time())
        if session.token_expires_at and (session.token_expires_at - now) <= 60:
            if session.refresh_token:
                try:
                    refreshed = _get_oauth(cfg).refresh_tokens(session.refresh_token)
                    store.update_tokens(
                        session.session_id,
                        access_token=refreshed["access_token"],
                        refresh_token=refreshed["refresh_token"],
                        token_expires_at=refreshed["token_expires_at"],
                    )
                    session = SessionRecord(
                        session_id=session.session_id,
                        provider=session.provider,
                        user_login=session.user_login,
                        user_name=session.user_name,
                        avatar_url=session.avatar_url,
                        access_token=refreshed["access_token"],
                        refresh_token=refreshed["refresh_token"],
                        token_expires_at=refreshed["token_expires_at"],
                        session_expires_at=session.session_expires_at,
                    )
                except AuthError:
                    store.delete_session(session.session_id)
                    return None
        return session

    def _require_auth_context(request: Request, cfg: dict[str, Any]) -> tuple[str, str]:
        """Return (token, auth_scheme) or raise 401 when OAuth mode has no valid session."""
        if _auth_mode(cfg) == "oauth":
            session = _resolve_session(request, cfg)
            if session is None or not session.access_token:
                raise HTTPException(status_code=401, detail="Authentication required")
            return session.access_token, "Bearer"
        if not secrets.gitea_token:
            raise HTTPException(status_code=503, detail="Gitea token is not configured")
        return secrets.gitea_token, "token"

    def _gitea_for_request(request: Request, cfg: dict[str, Any]) -> GiteaClient:
        token, scheme = _require_auth_context(request, cfg)
        routing = cfg["routing"]
        if gitea_client is not None:
            return gitea_client.with_routing(
                base_url=routing["gitea_url"],
                owner=routing["owner"],
                repo_discovery=routing.get("repo_discovery", "auto"),
                repo_visibility_mode=routing.get("repo_visibility_mode", "denylist"),
                exclude_repos=routing.get("exclude_repos", []),
                include_repos=routing.get("include_repos", []),
                new_idea_repo=routing["new_idea_repo"],
                type_labels=routing.get("type_labels"),
                triage_labels=routing["triage_labels"],
            )
        return GiteaClient(
            base_url=routing["gitea_url"],
            token=token,
            auth_scheme=scheme,
            owner=routing["owner"],
            repo_discovery=routing.get("repo_discovery", "auto"),
            repo_visibility_mode=routing.get("repo_visibility_mode", "denylist"),
            exclude_repos=routing.get("exclude_repos", []),
            include_repos=routing.get("include_repos", []),
            new_idea_repo=routing["new_idea_repo"],
            type_labels=routing.get("type_labels"),
            triage_labels=routing["triage_labels"],
        )

    def _dictation(cfg: dict[str, Any]) -> DictationClient:
        if dictation_client is not None:
            return dictation_client
        routing = cfg["routing"]
        return DictationClient(
            base_url=routing["dictation_core_url"],
            shared_key=secrets.voice_shared_key,
        )

    @app.get("/api/health")
    def get_health() -> dict[str, Any]:
        cfg = _current_config()
        mode = _auth_mode(cfg)
        oauth_ready = bool(
            secrets.oauth_client_id
            and secrets.oauth_client_secret
            and secrets.session_encryption_key
        )
        return {
            "ok": True,
            "auth_mode": mode,
            "oauth_configured": oauth_ready,
            "gitea_configured": oauth_ready if mode == "oauth" else bool(secrets.gitea_token),
            "voice_key_configured": bool(secrets.voice_shared_key),
            "voice_enabled": bool(cfg["behavior"].get("enable_voice", True)),
        }

    @app.get("/api/config")
    def get_config() -> dict[str, Any]:
        return public_client_config(_current_config())

    @app.put("/api/config")
    async def put_config(request: Request) -> dict[str, Any]:
        cfg = _current_config()
        _require_auth_context(request, cfg)
        try:
            payload = await request.json()
        except (ValueError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=422, detail="Invalid JSON payload") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="Config payload must be a JSON object")

        prepared = dict(payload)
        if isinstance(prepared.get("routing"), dict) and "dictation_core_url" not in prepared["routing"]:
            routing_copy = dict(prepared["routing"])
            routing_copy["dictation_core_url"] = cfg["routing"]["dictation_core_url"]
            prepared["routing"] = routing_copy

        try:
            validated = AppConfigModel.model_validate(prepared)
        except ValidationError as exc:
            sanitized_errors = [
                {
                    "loc": list(err.get("loc", [])),
                    "msg": str(err.get("msg", "Invalid value")),
                    "type": str(err.get("type", "value_error")),
                }
                for err in exc.errors()
            ]
            raise HTTPException(status_code=422, detail=sanitized_errors) from exc

        # Never allow UI payload to downgrade active OAuth mode to static token mode
        if _auth_mode(cfg) == "oauth":
            validated.auth.mode = "oauth"

        saved = save_app_config(
            validated,
            config_path=config_path,
            preserve_session_db_path=True,
        )
        return public_client_config(saved)

    @app.post("/api/config/reset")
    def post_config_reset(request: Request) -> dict[str, Any]:
        cfg = _current_config()
        _require_auth_context(request, cfg)
        restored = reset_app_config(
            config_path=config_path,
            preserve_auth_mode=_auth_mode(cfg),
            preserve_session_db_path=True,
        )
        return public_client_config(restored)

    @app.get("/api/settings/diagnostics")
    def get_settings_diagnostics(request: Request, probe: bool = False) -> dict[str, Any]:
        cfg = _current_config()
        _require_auth_context(request, cfg)
        mode = _auth_mode(cfg)
        session = _resolve_session(request, cfg) if mode == "oauth" else None

        if session is not None:
            user_info = {
                "login": session.user_login,
                "name": session.user_name,
                "avatar_url": session.avatar_url,
            }
            session_expires_at: str | None = datetime.fromtimestamp(
                session.session_expires_at, tz=UTC
            ).isoformat()
        else:
            user_info = {"login": "token", "name": "Static Token", "avatar_url": ""}
            session_expires_at = None

        oauth_ready = bool(
            secrets.oauth_client_id
            and secrets.oauth_client_secret
            and secrets.session_encryption_key
        )
        result: dict[str, Any] = {
            "user": user_info,
            "scopes": list(cfg["auth"].get("scopes", [])),
            "session_expires_at": session_expires_at,
            "auth_mode": mode,
            "oauth_configured": oauth_ready,
            "voice_key_configured": bool(secrets.voice_shared_key),
            "config_path": str(resolve_writable_config_path(config_path)),
            "config_override_active": is_config_override_active(config_path),
            "gitea_url": cfg["routing"]["gitea_url"],
            "dictation_core_url": cfg["routing"]["dictation_core_url"],
        }

        if probe:
            gitea_probe_client = _gitea_for_request(request, cfg)
            dict_probe_client = _dictation(cfg)
            result["probes"] = {
                "gitea": gitea_probe_client.probe_version(timeout=4.0),
                "dictation": dict_probe_client.probe_health(
                    url=cfg["routing"]["dictation_core_url"],
                    timeout=4.0,
                ),
            }
        return result

    @app.post("/api/settings/test-dictation")
    async def post_test_dictation(request: Request) -> dict[str, Any]:
        cfg = _current_config()
        _require_auth_context(request, cfg)
        raw_body = await request.body()
        requested_url: str | None = None
        if raw_body.strip():
            try:
                parsed = json.loads(raw_body.decode("utf-8"))
            except (ValueError, UnicodeDecodeError) as exc:
                raise HTTPException(status_code=422, detail="Invalid JSON payload") from exc
            if not isinstance(parsed, dict):
                raise HTTPException(status_code=422, detail="Payload must be a JSON object")
            if "url" in parsed and parsed["url"] is not None:
                requested_url = str(parsed["url"])

        target = requested_url if requested_url is not None else cfg["routing"]["dictation_core_url"]
        try:
            clean_url = validate_http_url(target, field_name="dictation_core_url")
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        return _dictation(cfg).probe_health(url=clean_url, timeout=4.0)

    @app.get("/api/auth/me")
    def get_auth_me(request: Request) -> dict[str, Any]:
        cfg = _current_config()
        mode = _auth_mode(cfg)
        provider = str(cfg.get("auth", {}).get("provider", "gitea"))
        if mode != "oauth":
            return {
                "authenticated": True,
                "mode": mode,
                "provider": provider,
                "user": {"login": "token", "name": "Static Token", "avatar_url": ""},
            }
        session = _resolve_session(request, cfg)
        if session is None:
            return {
                "authenticated": False,
                "mode": "oauth",
                "provider": provider,
                "login_url": "/auth/login",
                "oauth_configured": bool(
                    secrets.oauth_client_id
                    and secrets.oauth_client_secret
                    and secrets.session_encryption_key
                ),
            }
        return {
            "authenticated": True,
            "mode": "oauth",
            "provider": session.provider,
            "user": {
                "login": session.user_login,
                "name": session.user_name,
                "avatar_url": session.avatar_url,
            },
        }

    @app.get("/auth/login")
    def auth_login(request: Request, next: str = "/") -> RedirectResponse:
        safe_next = sanitize_next_path(next)
        cfg = _current_config()
        if _auth_mode(cfg) != "oauth":
            return RedirectResponse(url=safe_next, status_code=302)
        try:
            store = _get_store(cfg)
            provider = _get_oauth(cfg)
            redirect_uri = f"{_request_origin(request)}/auth/callback"
            verifier, challenge = make_pkce_pair()
            state = store.create_oauth_state(
                code_verifier=verifier,
                redirect_uri=redirect_uri,
                next_path=safe_next,
            )
            authorize_url = provider.build_authorize_url(
                redirect_uri=redirect_uri,
                state=state,
                code_challenge=challenge,
            )
        except AuthError as exc:
            err_q = urlencode({"auth_error": str(exc)})
            return RedirectResponse(url=f"/?{err_q}", status_code=302)
        return RedirectResponse(url=authorize_url, status_code=302)

    @app.get("/auth/callback")
    def auth_callback(
        request: Request,
        code: str = "",
        state: str = "",
        error: str = "",
        error_description: str = "",
    ) -> RedirectResponse:
        cfg = _current_config()
        if error:
            msg = error_description or error
            return RedirectResponse(url=f"/?{urlencode({'auth_error': msg})}", status_code=302)
        if not code or not state:
            return RedirectResponse(
                url=f"/?{urlencode({'auth_error': 'Missing OAuth code or state'})}",
                status_code=302,
            )
        try:
            store = _get_store(cfg)
            provider = _get_oauth(cfg)
            verifier, redirect_uri, next_path = store.consume_oauth_state(state)
            tokens = provider.exchange_code(
                code=code,
                redirect_uri=redirect_uri,
                code_verifier=verifier,
            )
            profile = provider.fetch_user(tokens["access_token"])
            ttl_h = int(cfg["auth"].get("session_ttl_hours", 168))
            session = store.create_session(
                provider=provider.name,
                user_login=profile["login"],
                user_name=profile["name"],
                avatar_url=profile["avatar_url"],
                access_token=tokens["access_token"],
                refresh_token=tokens["refresh_token"],
                token_expires_at=tokens["token_expires_at"],
                session_ttl_hours=ttl_h,
            )
        except AuthError as exc:
            return RedirectResponse(url=f"/?{urlencode({'auth_error': str(exc)})}", status_code=302)

        resp = RedirectResponse(url=sanitize_next_path(next_path), status_code=302)
        resp.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=session.session_id,
            max_age=ttl_h * 3600,
            httponly=True,
            secure=_is_secure_request(request),
            samesite="lax",
            path="/",
        )
        return resp

    @app.post("/auth/logout")
    def auth_logout(request: Request) -> JSONResponse:
        cfg = _current_config()
        sid = request.cookies.get(SESSION_COOKIE_NAME, "").strip()
        if sid and _auth_mode(cfg) == "oauth":
            try:
                _get_store(cfg).delete_session(sid)
            except AuthError:
                pass
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(
            key=SESSION_COOKIE_NAME,
            path="/",
            httponly=True,
            secure=_is_secure_request(request),
            samesite="lax",
        )
        return resp

    @app.get("/api/state")
    def get_state(request: Request) -> dict[str, Any]:
        cfg = _current_config()
        client = _gitea_for_request(request, cfg)
        try:
            loaded = client.load_state()
        except GiteaError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        return {
            "repos": loaded["repos"],
            "all_repos": loaded["all_repos"],
            "issues": loaded["issues"],
            "config": public_client_config(cfg),
        }

    @app.post("/api/issues")
    def post_issue(request: Request, body: CreateIssueRequest) -> JSONResponse:
        cfg = _current_config()
        client = _gitea_for_request(request, cfg)
        try:
            created = client.create_issue(
                repo=body.repo,
                issue_type=body.type,
                title=body.title,
                description=body.description,
                triage_label=body.triage,
            )
        except GiteaError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        return JSONResponse(status_code=201, content={"issue": created})

    @app.post("/api/issues/{owner}/{repo}/{number}/triage")
    def post_triage(
        request: Request,
        owner: str,
        repo: str,
        number: int,
        body: UpdateTriageRequest,
    ) -> dict[str, Any]:
        cfg = _current_config()
        client = _gitea_for_request(request, cfg)
        try:
            updated = client.set_triage_label(
                owner=owner,
                repo=repo,
                number=number,
                new_triage_label=body.triage,
            )
        except GiteaError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        return {"issue": updated}

    @app.post("/api/issues/{owner}/{repo}/{number}/close")
    def post_close_issue(request: Request, owner: str, repo: str, number: int) -> dict[str, Any]:
        cfg = _current_config()
        client = _gitea_for_request(request, cfg)
        try:
            closed = client.close_issue(owner=owner, repo=repo, number=number)
        except GiteaError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        return {"issue": closed}

    @app.post("/api/dictation")
    async def post_dictation(request: Request) -> dict[str, Any]:
        cfg = _current_config()
        _require_auth_context(request, cfg)
        if (
            cfg["behavior"].get("voice_provider") == "disabled"
            or not cfg["behavior"].get("enable_voice", True)
        ):
            raise HTTPException(status_code=403, detail="Voice dictation is disabled in config.json")
        content_len = request.headers.get("content-length")
        if content_len:
            try:
                if int(content_len) > MAX_DICTATION_BYTES:
                    raise HTTPException(status_code=413, detail="Audio payload exceeds 15 MB limit")
            except ValueError:
                pass
        pcm_bytes = await request.body()
        if len(pcm_bytes) > MAX_DICTATION_BYTES:
            raise HTTPException(status_code=413, detail="Audio payload exceeds 15 MB limit")
        client = _dictation(cfg)
        try:
            result = client.transcribe_pcm(pcm_bytes)
        except DictationError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        return {"text": result["text"]}

    if WEB_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

    @app.get("/font.css")
    def get_font_css() -> FileResponse:
        font_file = WEB_DIR / "font.css"
        if not font_file.exists():
            raise HTTPException(status_code=404, detail="font.css missing")
        return FileResponse(font_file)

    @app.get("/")
    def get_index() -> FileResponse:
        index_file = WEB_DIR / "index.html"
        if not index_file.exists():
            raise HTTPException(status_code=404, detail="Frontend bundle missing")
        return FileResponse(index_file)

    return app


app = create_app()
