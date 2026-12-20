"""HMAC-signed dictation client targeting Mac Voice Core (/core/transcribe_dictation)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from typing import Any

import httpx

from ticket_tracker.config import validate_http_url


class DictationError(RuntimeError):
    """Raised when forwarding audio to Mac Dictation Core fails."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


def sign_voice_request(
    shared_key: bytes,
    method: str,
    path: str,
    body: bytes,
    *,
    timestamp: int | None = None,
    nonce: str | None = None,
) -> dict[str, str]:
    """Sign request headers using timestamp, nonce, method, path, and SHA-256 body hash."""
    ts = int(time.time()) if timestamp is None else timestamp
    req_nonce = secrets.token_hex(16) if nonce is None else nonce
    sha256_hex = hashlib.sha256(body).hexdigest()
    canonical = f"{ts}.{req_nonce}.{method.upper()}.{path}.{sha256_hex}"
    signature = hmac.new(shared_key, canonical.encode("utf-8"), hashlib.sha256).hexdigest()
    return {
        "X-Voice-Timestamp": str(ts),
        "X-Voice-Nonce": req_nonce,
        "X-Voice-Signature": signature,
    }


class DictationClient:
    """Forwards 16 kHz mono PCM audio to Mac Dictation Core."""

    def __init__(
        self,
        base_url: str,
        shared_key: bytes,
        *,
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.shared_key = shared_key
        self._client = client or httpx.Client(timeout=httpx.Timeout(30.0, connect=4.0))

    def probe_health(self, url: str | None = None, timeout: float = 4.0) -> dict[str, Any]:
        """Probe {clean_url}/health and return sanitized reachability status."""
        target = self.base_url if url is None else url
        clean_url = validate_http_url(target, field_name="dictation_core_url")
        started = time.perf_counter()
        try:
            resp = self._client.get(f"{clean_url}/health", timeout=timeout)
            latency_ms = int((time.perf_counter() - started) * 1000)
            if 200 <= resp.status_code < 300:
                return {
                    "ok": True,
                    "status_code": resp.status_code,
                    "detail": "OK",
                    "latency_ms": latency_ms,
                }
            return {
                "ok": False,
                "status_code": resp.status_code,
                "detail": f"HTTP {resp.status_code}",
                "latency_ms": latency_ms,
            }
        except httpx.TimeoutException:
            latency_ms = int((time.perf_counter() - started) * 1000)
            secs = int(timeout) if float(timeout).is_integer() else timeout
            return {
                "ok": False,
                "status_code": None,
                "detail": f"Request timed out ({secs}s)",
                "latency_ms": latency_ms,
            }
        except httpx.HTTPError:
            latency_ms = int((time.perf_counter() - started) * 1000)
            return {
                "ok": False,
                "status_code": None,
                "detail": "Connection failed",
                "latency_ms": latency_ms,
            }

    def transcribe_pcm(self, pcm_bytes: bytes, *, retry_count: int = 1) -> dict[str, Any]:
        """POST raw 16 kHz Int16 PCM bytes to /core/transcribe_dictation."""
        if not self.base_url:
            raise DictationError("dictation_core_url is not configured", status_code=503)
        if not self.shared_key:
            raise DictationError("Voice HMAC shared key is not configured", status_code=503)
        if not pcm_bytes:
            raise DictationError("No audio captured", status_code=400)

        canonical_path = f"/core/transcribe_dictation?retry_count={retry_count}"
        headers = sign_voice_request(self.shared_key, "POST", canonical_path, pcm_bytes)
        headers["Content-Type"] = "application/octet-stream"

        try:
            resp = self._client.post(
                f"{self.base_url}{canonical_path}",
                headers=headers,
                content=pcm_bytes,
            )
        except httpx.HTTPError as exc:
            raise DictationError(
                f"Mac Dictation Core unreachable: {exc}",
                status_code=503,
            ) from exc

        if resp.status_code >= 400:
            detail = resp.text.strip()[:240]
            raise DictationError(
                f"Dictation Core HTTP {resp.status_code}: {detail or resp.reason_phrase}",
                status_code=502 if resp.status_code >= 500 else resp.status_code,
            )
        data = resp.json() if resp.content else {}
        text = str(data.get("text") or data.get("transcript") or "").strip()
        return {"text": text, "raw": data}
