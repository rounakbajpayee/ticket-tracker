# Ticket Tracker

Self-hosted Gitea issue intake and triage dashboard with OAuth2 sign-in.

## Map

| Path | Role |
|---|---|
| `app.py`, `src/ticket_tracker/` | CLI entrypoint, FastAPI server, config schema, OAuth2 store, Gitea and dictation clients. |
| `web/` | HTML shell, stylesheet, and zero-bundler `/static/` JS modules. |
| `tests/` | Invariant, config, auth, API, and Chromium Playwright tests. |
| `config.json`, `deploy/` | Non-secret defaults and systemd, nginx, and release install templates. |

## Pointers

- Project context and handoff: [docs/CONTEXT.md](docs/CONTEXT.md).
- Issue tracker: [docs/agents/issue-tracker.md](docs/agents/issue-tracker.md).
- Review rules: [CODING_STANDARDS.md](CODING_STANDARDS.md).
- Design: [docs/specs/2026-12-20-ticket-tracker-design.md](docs/specs/2026-12-20-ticket-tracker-design.md).

## Checks

```text
git config core.hooksPath .githooks
ruff check src tests app.py
mypy src app.py
python -m pytest -q tests
```

Write secrets only in environment variables. Never commit real hostnames or private IP addresses.
