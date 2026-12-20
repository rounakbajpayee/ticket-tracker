# Security Policy

## Supported versions

Only the latest release on `main` receives security fixes.

## Reporting a vulnerability

Do not open a public issue. Use GitHub **Security → Report a vulnerability** (private advisory) on this repository. Include the affected version, reproduction steps, and impact. We aim to acknowledge reports within 7 days.

## Built-in controls

- Mandatory OAuth2 Authorization Code with PKCE (`S256`) and single-use CSRF state. No static token fallback in OAuth mode.
- Access and refresh tokens are encrypted at rest with Fernet in SQLite (`0600` file permissions created atomically before first open). Sessions use `HttpOnly`, `SameSite=Lax` cookies.
- Mutating endpoints reject cross-site `Sec-Fetch-Site` and mismatched `Origin` headers with HTTP `403`.
- HTTP responses set `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and a strict `Content-Security-Policy`.
- OAuth `next` return paths accept relative paths only. External URLs are rejected.
- Settings URLs are validated: only `http` and `https`, no userinfo, query, or fragment, no non-standard numeric/octal/hex IP encodings, and link-local and cloud metadata addresses are blocked.
- Audio uploads on `POST /api/dictation` are capped at 15 MB (HTTP `413`).
- Health probes never send credentials to a configured URL.
- Markdown is rendered by a local sanitizing renderer. Raw HTML is escaped, unsafe link schemes are removed, and ticket/toast links pass through `sanitizeUrl()`.
- Secrets are read only from environment variables and are never stored in `config.json`, exported settings, or API responses.
- The web app loads no third-party scripts, styles, or fonts.

## Trust model

Ticket Tracker is designed for **single-operator self-hosted deployments**. An authenticated operator can change `routing.gitea_url` and `routing.dictation_core_url` via `PUT /api/config`. Do not expose the same instance to untrusted multi-user sign-ins without locking those fields to server-side environment variables or an admin role.

## Deployment advice

Serve the app over HTTPS only and set `TICKET_TRACKER_PUBLIC_URL` explicitly when running behind a reverse proxy. Keep it on a private network when possible. Keep `SESSION_ENCRYPTION_KEY` and OAuth secrets outside the repository. Rotate them if exposed.
