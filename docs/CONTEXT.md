# Ticket Tracker Context and Handoff

Last updated: 2026-12-20. Status: `v0.1.0` sanitized MIT open-source release candidate.

## 1. Purpose and design decisions

- **Single forge source of truth:** All issues, labels, and state live on the configured Gitea server. No second queue database is maintained.
- **Standalone repository:** Extracted out of its original parent project into a dedicated repository so it can ship with its own issues, releases, CI, and public GitHub mirror.
- **UI architecture:** Hybrid dashboard (Monitor strip + cross-repo Queue + Inspect/Compose panel) with zero bundler and zero external CDNs. Subsystems live under `web/` (`styles.css`, `markdown.js`, `url-state.js`, `dictation.js`, `settings.js`).
- **Config model:** Non-secret UI, routing, workflow, voice, and theme settings live in `config.json` and can be edited 1:1 in the Settings screen. Changes persist atomically to `TICKET_TRACKER_CONFIG_OVERRIDE`. Secrets live only in environment variables.
- **Auth model:** Mandatory OAuth2 Authorization Code + PKCE (`S256`) with Fernet-encrypted SQLite sessions and no static bot-token fallback in OAuth mode. Designed for single-operator self-hosted use (see `SECURITY.md`).
- **State persistence:** View state (selected ticket, filters, sort, mode, fullscreen compose, mobile pane) persists in URL query parameters with `pushState`/`replaceState` and `popstate`. Unsaved Compose drafts persist in browser `localStorage` (`ticket-tracker-draft-v1`).
- **Voice defaults:** Defaults to browser `web_speech` so public self-hosters need no extra server. Optional self-hosted HTTP dictation uses HMAC-SHA256 canonical path+query signing with click-to-toggle mic buttons inside Title and Description.
- **Public mirroring model:** One-way Gitea Push Mirror to a public GitHub repository with GitHub Actions CI/release workflows. Community PRs are fetched and merged manually on demand via a local `github` remote.

## 2. Completed in `v0.1.0`

- Unified cross-repo Monitor strip (repo-scoped KPIs, dynamic triage stages, stale-hour thresholds) and sortable Queue (`Stale first`, `Newest first`, `Oldest first`, `Recently updated`).
- Safe GFM Markdown renderer (`web/markdown.js`) with Inspect, fullscreen Description modal, and Compose Write/Preview toggle.
- Two-click ticket close, duplicate-title warning, and full-screen Compose with Minimize and draft preservation across refresh.
- URL deep linking, Back/Forward support, clickable `Ticket Tracker` home reset, and validated relative `next` redirect across OAuth login.
- Five-tab Settings dialog (Repos & Routing, Workflow & Queue, Voice, Appearance with 4 theme presets + 20 hex tokens, Auth & Diagnostics with Export/Import/Reset).
- Repo guardrails: `ruff` (including `SLF001`), `mypy`, `.githooks/pre-commit`, `tests/test_invariants.py`, split test suite including headless Chromium Playwright E2E checks at `1440x900` and `390x844`.
- Open-source packaging: MIT `LICENSE`, `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `Dockerfile`, `docker-compose.yml`, `.github/workflows/ci.yml`, `.github/workflows/release.yml`, and sanitized public defaults.
- Security hardening: atomic `0600` SQLite creation, HTTP security headers + CSP, CSRF `Origin`/`Sec-Fetch-Site` checks, 15 MB dictation upload cap, `sanitizeUrl()` on ticket/toast links, numeric/octal/hex IPv4 rejection in `validate_http_url`, `chmod 700 /data` in Docker, and `env:` tag interpolation in `release.yml`.

## 3. Open backlog and next steps

1. **GitHub provider support (Issue #3):** Add `GitHubOAuthProvider`, `GitHubClient` (filtering pull requests out of the issues API), `auth.provider: "gitea" | "github"`, Settings provider switcher, and transport/error tests.
2. **Public GitHub mirror:** Create the empty public GitHub repo, push the clean squashed `v0.1.0` root commit, and configure a Gitea Push Mirror (fine-grained token scoped to that single repo).
3. **Optional hardening for multi-user mode:** Lock `routing.gitea_url` and `routing.dictation_core_url` to env vars or an admin role before exposing one instance to multiple untrusted users.
4. **Upstream warnings:** Monitor two `websockets.legacy` deprecation warnings from `uvicorn`.

## 4. Lessons from recent conversation (retro summary)

- **URL state vs draft state:** Syncing `mode=compose` in the URL does not protect unsaved form text. Persist draft fields in `localStorage` and modal/fullscreen flags in the URL together, and cover reload flows in E2E tests.
- **Test default isolation:** Unit tests that implicitly expect private config defaults (`new_idea_repo`, `voice_provider`) fail when defaults are sanitized for open source. Pass explicit fixture values inside tests.
- **PowerShell file I/O:** `.NET` `[IO.File]::*` ignores PowerShell `Push-Location`; always pass absolute paths.
- **Security audit timing:** Run the security and privacy scan before the first public push and squash history when early commits contained private hostnames or IPs.
