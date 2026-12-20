# Ticket Tracker Design

## Purpose

Ticket Tracker gives an operator one web screen to file bugs, features, and ideas across all Gitea repositories, inspect open tickets, change triage labels, close tickets, and dictate into Title or Description.

## Goals

- Use the forge as the only source of truth. No second queue database.
- Require OAuth2 Authorization Code with PKCE. Attribute every action to the signed-in user.
- Discover repositories and labels at runtime.
- Load branding, typography, palettes, behavior, auth, and routing from `config.json`. Edit them in the Settings screen.
- Keep view state in the URL and the compose draft in browser storage so refresh keeps the view.
- Render Description as sanitized Markdown.

## Non-goals

- No dual-write to a second forge in version 1.
- No static token fallback in OAuth mode.
- No secrets in `config.json`.

## Architecture

```text
Browser (Monitor strip, Queue, Inspect/Compose, Settings)
   |
   +-- GET  /auth/login, /auth/callback     Gitea OAuth2 PKCE (S256)
   +-- POST /auth/logout, GET /api/auth/me  Encrypted SQLite session store (Fernet)
   +-- GET  /api/config, /api/health
   +-- PUT  /api/config, POST /api/config/reset
   +-- GET  /api/state                      Gitea REST API
   +-- POST /api/issues, .../triage, .../close
   +-- POST /api/dictation                  Optional HTTP dictation service (HMAC-SHA256)
```

## Secrets

`GITEA_OAUTH_CLIENT_ID`, `GITEA_OAUTH_CLIENT_SECRET`, `SESSION_ENCRYPTION_KEY`, `VOICE_SHARED_KEY`. Read from the environment only.
