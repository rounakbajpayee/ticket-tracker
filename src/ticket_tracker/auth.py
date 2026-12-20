"""OAuth2 PKCE authentication and Fernet encrypted-at-rest session store."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
from cryptography.fernet import Fernet, InvalidToken


class AuthError(RuntimeError):
    """Raised when OAuth flow or session decryption fails."""

    def __init__(self, message: str, status_code: int = 401) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class SessionRecord:
    """Decrypted user session loaded from the encrypted SQLite store."""

    session_id: str
    provider: str
    user_login: str
    user_name: str
    avatar_url: str
    access_token: str
    refresh_token: str
    token_expires_at: int
    session_expires_at: int


MAX_NEXT_PATH_LEN = 512


def sanitize_next_path(next_path: str | None) -> str:
    """Validate and return a safe relative return path, or '/' if invalid."""
    if not next_path or not isinstance(next_path, str):
        return "/"
    if len(next_path) > MAX_NEXT_PATH_LEN:
        return "/"
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in next_path):
        return "/"
    if not next_path.startswith("/") or next_path.startswith("//") or next_path.startswith("/\\"):
        return "/"
    parsed = urlparse(next_path)
    if parsed.scheme or parsed.netloc:
        return "/"
    return next_path


def make_pkce_pair() -> tuple[str, str]:
    """Return (code_verifier, S256 code_challenge)."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _normalize_fernet_key(raw_key: str) -> bytes:
    """Validate a Fernet key or derive a deterministic 32-byte key from a secret."""
    clean = raw_key.strip()
    if not clean:
        raise AuthError("SESSION_ENCRYPTION_KEY is not configured", status_code=503)
    raw_bytes = clean.encode("ascii")
    try:
        Fernet(raw_bytes)
        return raw_bytes
    except (ValueError, TypeError):
        derived = base64.urlsafe_b64encode(hashlib.sha256(clean.encode("utf-8")).digest())
        return derived


class EncryptedSessionStore:
    """SQLite store encrypting OAuth access/refresh tokens at rest with Fernet."""

    def __init__(self, db_path: Path | str, encryption_key: str) -> None:
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._fernet = Fernet(_normalize_fernet_key(encryption_key))
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        try:
            fd = os.open(str(self.db_path), os.O_CREAT | os.O_RDWR, 0o600)
            os.close(fd)
        except OSError:
            pass
        try:
            os.chmod(self.db_path, 0o600)
        except OSError:
            pass
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS oauth_states (
                    state TEXT PRIMARY KEY,
                    code_verifier_enc BLOB NOT NULL,
                    redirect_uri TEXT NOT NULL,
                    next_path TEXT NOT NULL DEFAULT '/',
                    expires_at INTEGER NOT NULL
                )
                """
            )
            cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(oauth_states)").fetchall()
            }
            if "next_path" not in cols:
                conn.execute(
                    "ALTER TABLE oauth_states ADD COLUMN next_path TEXT NOT NULL DEFAULT '/'"
                )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    provider TEXT NOT NULL,
                    user_login TEXT NOT NULL,
                    user_name TEXT NOT NULL,
                    avatar_url TEXT NOT NULL,
                    tokens_enc BLOB NOT NULL,
                    token_expires_at INTEGER NOT NULL,
                    session_expires_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                )
                """
            )
            conn.commit()
        try:
            os.chmod(self.db_path, 0o600)
        except OSError:
            pass

    def _purge_expired(self, conn: sqlite3.Connection, now: int) -> None:
        conn.execute("DELETE FROM oauth_states WHERE expires_at < ?", (now,))
        conn.execute("DELETE FROM sessions WHERE session_expires_at < ?", (now,))

    def create_oauth_state(
        self,
        *,
        code_verifier: str,
        redirect_uri: str,
        next_path: str = "/",
        ttl_s: int = 600,
    ) -> str:
        """Persist a single-use OAuth state, encrypted PKCE verifier, and return path."""
        state = secrets.token_urlsafe(32)
        now = int(time.time())
        safe_next = sanitize_next_path(next_path)
        enc = self._fernet.encrypt(code_verifier.encode("utf-8"))
        with self._lock, self._connect() as conn:
            self._purge_expired(conn, now)
            conn.execute(
                """
                INSERT INTO oauth_states (state, code_verifier_enc, redirect_uri, next_path, expires_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (state, enc, redirect_uri, safe_next, now + ttl_s),
            )
            conn.commit()
        return state

    def consume_oauth_state(self, state: str) -> tuple[str, str, str]:
        """Atomically validate and delete a single-use OAuth state."""
        now = int(time.time())
        with self._lock, self._connect() as conn:
            self._purge_expired(conn, now)
            row = conn.execute(
                "SELECT code_verifier_enc, redirect_uri, next_path, expires_at FROM oauth_states WHERE state = ?",
                (state,),
            ).fetchone()
            conn.execute("DELETE FROM oauth_states WHERE state = ?", (state,))
            conn.commit()

        if row is None or int(row["expires_at"]) < now:
            raise AuthError("Invalid or expired OAuth state", status_code=400)
        try:
            verifier = self._fernet.decrypt(bytes(row["code_verifier_enc"])).decode("utf-8")
        except InvalidToken as exc:
            raise AuthError("Corrupted OAuth state payload", status_code=400) from exc
        next_path = sanitize_next_path(str(row["next_path"] or "/"))
        return verifier, str(row["redirect_uri"]), next_path

    def create_session(
        self,
        *,
        provider: str,
        user_login: str,
        user_name: str,
        avatar_url: str,
        access_token: str,
        refresh_token: str,
        token_expires_at: int,
        session_ttl_hours: int = 168,
    ) -> SessionRecord:
        """Encrypt and persist a new authenticated session."""
        session_id = secrets.token_urlsafe(32)
        now = int(time.time())
        session_expires_at = now + max(1, int(session_ttl_hours)) * 3600
        payload = json.dumps(
            {
                "access_token": access_token,
                "refresh_token": refresh_token,
            }
        ).encode("utf-8")
        tokens_enc = self._fernet.encrypt(payload)

        with self._lock, self._connect() as conn:
            self._purge_expired(conn, now)
            conn.execute(
                """
                INSERT INTO sessions (
                    session_id, provider, user_login, user_name, avatar_url,
                    tokens_enc, token_expires_at, session_expires_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    provider,
                    user_login,
                    user_name,
                    avatar_url,
                    tokens_enc,
                    int(token_expires_at),
                    session_expires_at,
                    now,
                ),
            )
            conn.commit()

        return SessionRecord(
            session_id=session_id,
            provider=provider,
            user_login=user_login,
            user_name=user_name,
            avatar_url=avatar_url,
            access_token=access_token,
            refresh_token=refresh_token,
            token_expires_at=int(token_expires_at),
            session_expires_at=session_expires_at,
        )

    def get_session(self, session_id: str) -> SessionRecord | None:
        """Load and decrypt a non-expired session by cookie ID."""
        if not session_id:
            return None
        now = int(time.time())
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                return None
            if int(row["session_expires_at"]) < now:
                conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
                conn.commit()
                return None

        try:
            tokens = json.loads(self._fernet.decrypt(bytes(row["tokens_enc"])).decode("utf-8"))
        except (InvalidToken, ValueError):
            self.delete_session(session_id)
            return None

        return SessionRecord(
            session_id=str(row["session_id"]),
            provider=str(row["provider"]),
            user_login=str(row["user_login"]),
            user_name=str(row["user_name"]),
            avatar_url=str(row["avatar_url"]),
            access_token=str(tokens.get("access_token") or ""),
            refresh_token=str(tokens.get("refresh_token") or ""),
            token_expires_at=int(row["token_expires_at"]),
            session_expires_at=int(row["session_expires_at"]),
        )

    def update_tokens(
        self,
        session_id: str,
        *,
        access_token: str,
        refresh_token: str,
        token_expires_at: int,
    ) -> None:
        """Re-encrypt and store refreshed OAuth tokens."""
        now = int(time.time())
        payload = json.dumps(
            {
                "access_token": access_token,
                "refresh_token": refresh_token,
            }
        ).encode("utf-8")
        tokens_enc = self._fernet.encrypt(payload)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE sessions
                SET tokens_enc = ?, token_expires_at = ?, updated_at = ?
                WHERE session_id = ?
                """,
                (tokens_enc, int(token_expires_at), now, session_id),
            )
            conn.commit()

    def delete_session(self, session_id: str) -> None:
        """Delete a session row on logout or invalidation."""
        if not session_id:
            return
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
            conn.commit()


class GiteaOAuthProvider:
    """OAuth2 Authorization Code + PKCE client for Gitea."""

    name = "gitea"

    def __init__(
        self,
        *,
        base_url: str,
        client_id: str,
        client_secret: str,
        scopes: list[str] | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.client_id = client_id.strip()
        self.client_secret = client_secret.strip()
        self.scopes = list(scopes or ["read:user", "read:repository", "write:issue"])
        self._client = client or httpx.Client(timeout=httpx.Timeout(15.0, connect=5.0))

    def _require_credentials(self) -> None:
        if not self.client_id or not self.client_secret:
            raise AuthError(
                "Gitea OAuth credentials (GITEA_OAUTH_CLIENT_ID / GITEA_OAUTH_CLIENT_SECRET) are not configured",
                status_code=503,
            )

    def build_authorize_url(
        self,
        *,
        redirect_uri: str,
        state: str,
        code_challenge: str,
    ) -> str:
        """Build the browser redirect URL for Gitea OAuth2 consent."""
        self._require_credentials()
        query = urlencode(
            {
                "client_id": self.client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "state": state,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
                "scope": " ".join(self.scopes),
            }
        )
        return f"{self.base_url}/login/oauth/authorize?{query}"

    def exchange_code(
        self,
        *,
        code: str,
        redirect_uri: str,
        code_verifier: str,
    ) -> dict[str, Any]:
        """Exchange authorization code + PKCE verifier for access and refresh tokens."""
        self._require_credentials()
        try:
            resp = self._client.post(
                f"{self.base_url}/login/oauth/access_token",
                headers={"Accept": "application/json"},
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "code_verifier": code_verifier,
                },
            )
        except httpx.HTTPError as exc:
            raise AuthError(f"Gitea OAuth token request failed: {exc}", status_code=502) from exc

        if resp.status_code >= 400:
            raise AuthError(
                f"Gitea OAuth token exchange failed (HTTP {resp.status_code})",
                status_code=401,
            )
        data = resp.json()
        access_token = str(data.get("access_token") or "")
        if not access_token:
            raise AuthError("Gitea OAuth response missing access_token", status_code=401)
        expires_in = int(data.get("expires_in") or 3600)
        return {
            "access_token": access_token,
            "refresh_token": str(data.get("refresh_token") or ""),
            "token_expires_at": int(time.time()) + expires_in,
        }

    def refresh_tokens(self, refresh_token: str) -> dict[str, Any]:
        """Exchange refresh_token for a new access_token and refresh_token pair."""
        self._require_credentials()
        if not refresh_token:
            raise AuthError("No refresh token available", status_code=401)
        try:
            resp = self._client.post(
                f"{self.base_url}/login/oauth/access_token",
                headers={"Accept": "application/json"},
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                },
            )
        except httpx.HTTPError as exc:
            raise AuthError(f"Gitea OAuth refresh failed: {exc}", status_code=502) from exc

        if resp.status_code >= 400:
            raise AuthError("Session expired — please sign in again", status_code=401)
        data = resp.json()
        access_token = str(data.get("access_token") or "")
        if not access_token:
            raise AuthError("Gitea OAuth refresh missing access_token", status_code=401)
        expires_in = int(data.get("expires_in") or 3600)
        return {
            "access_token": access_token,
            "refresh_token": str(data.get("refresh_token") or refresh_token),
            "token_expires_at": int(time.time()) + expires_in,
        }

    def fetch_user(self, access_token: str) -> dict[str, str]:
        """Fetch authenticated Gitea user identity for session attribution."""
        try:
            resp = self._client.get(
                f"{self.base_url}/api/v1/user",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
            )
        except httpx.HTTPError as exc:
            raise AuthError(f"Failed to read Gitea user profile: {exc}", status_code=502) from exc

        if resp.status_code >= 400:
            raise AuthError("Failed to verify Gitea user identity", status_code=401)
        data = resp.json()
        login = str(data.get("login") or data.get("username") or "").strip()
        if not login:
            raise AuthError("Gitea user profile missing login", status_code=401)
        return {
            "login": login,
            "name": str(data.get("full_name") or login),
            "avatar_url": str(data.get("avatar_url") or ""),
        }
