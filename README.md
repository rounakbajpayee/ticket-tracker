# Ticket Tracker

A small self-hosted web app to file, triage, and close issues across all your Gitea repositories from one fast screen.

- **Unified queue** across every repository you can access, with a Monitor strip, stale-first sorting, and repo, stage, and type filters.
- **Compose** bugs, features, and new ideas. Drafts survive a browser refresh. Description supports safe Markdown with Write and Preview.
- **Gitea OAuth2 sign-in** (Authorization Code + PKCE). Every action is attributed to the signed-in user. Tokens are encrypted at rest.
- **Voice dictation** into Title and Description (browser Web Speech API, or a self-hosted HTTP dictation service).
- **Settings screen** mapped one-to-one to `config.json`: repositories, workflow defaults, voice, theme, and diagnostics.
- **Deep links**: the URL keeps your ticket, filters, and compose state across refresh.

## Quick start (Docker)

1. In Gitea, open **Settings → Applications → Manage OAuth2 Applications**. Create an application with redirect URI `http://127.0.0.1:8765/auth/callback` (use your public URL in production).
2. Create `.env` next to `docker-compose.yml`:

   ```text
   GITEA_OAUTH_CLIENT_ID=<client id>
   GITEA_OAUTH_CLIENT_SECRET=<client secret>
   SESSION_ENCRYPTION_KEY=<output of the command below>
   TICKET_TRACKER_PUBLIC_URL=http://127.0.0.1:8765
   ```

   Generate the key: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`

3. Set `routing.gitea_url` in `config.json` to your Gitea URL (or change it later in the Settings screen).
4. Run `docker compose up -d` and open `http://127.0.0.1:8765`.

## Quick start (Python)

```bash
pip install -e ".[dev]"
export GITEA_OAUTH_CLIENT_ID=... GITEA_OAUTH_CLIENT_SECRET=... SESSION_ENCRYPTION_KEY=...
python app.py
```

## Configuration

Non-secret settings live in `config.json` (override the path with `TICKET_TRACKER_CONFIG`). Changes made in the Settings screen are saved to the file named by `TICKET_TRACKER_CONFIG_OVERRIDE` and merged over the defaults.

| Variable | Purpose |
|---|---|
| `GITEA_OAUTH_CLIENT_ID`, `GITEA_OAUTH_CLIENT_SECRET` | Gitea OAuth2 application credentials (required). |
| `SESSION_ENCRYPTION_KEY` | Fernet key that encrypts stored tokens (required). |
| `TICKET_TRACKER_PUBLIC_URL` | Public origin used for the OAuth redirect URI. |
| `TICKET_TRACKER_SESSION_DB` | SQLite session file (default `~/.config/ticket-tracker/sessions.db`). |
| `TICKET_TRACKER_CONFIG_OVERRIDE` | Writable file for Settings changes. |
| `TICKET_TRACKER_HOST`, `TICKET_TRACKER_PORT` | Bind address and port (default `127.0.0.1:8765`). |
| `VOICE_SHARED_KEY`, `VOICE_SHARED_KEY_FILE` | HMAC key for an optional HTTP dictation service. |

Secrets are read only from the environment and are never written to `config.json`.

## Deploy behind a reverse proxy

Run the app on `127.0.0.1:8765` and put a TLS reverse proxy in front of it. Templates are in `deploy/` (`ticket-tracker.service`, `nginx-ticket-tracker.conf`, `deploy_release.sh`). Restrict access to your network if the instance is private.

## Development

```bash
pip install -e ".[dev]"
git config core.hooksPath .githooks
ruff check src tests app.py && mypy src app.py && python -m pytest -q tests
```

Browser tests need Chromium: `python -m playwright install chromium`.

## Security

See [SECURITY.md](SECURITY.md). Report vulnerabilities privately.

## License

[MIT](LICENSE)
