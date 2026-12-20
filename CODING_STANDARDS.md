# Coding Standards (Code Review Only)

Apply these judgement rules during code review. Mechanical checks live in `pyproject.toml` and `tests/test_invariants.py`.

## Frontend modularity

- Put each new UI subsystem in a dedicated `/static/<module>.js` file under `web/` instead of adding inline blocks to `web/index.html`.
- Keep CSS in `web/styles.css`. Keep only the pre-paint theme script inline in `<head>`.
- Load zero external CDNs and embed zero internal hosts or private IPs in `web/`.

## Configuration lifecycle

- Wire every new `config.json` field end-to-end: Pydantic schema, merge/overlay behavior, `/api/config` serialization, Settings UI binding, and delete or reset behavior.
- Verify that clearing or resetting an optional map or list stays cleared after reload instead of resurrecting defaults.
- Never allow a non-secret config field or API payload to hold secrets or downgrade `auth.mode`.
- Pass explicit config fixture values in tests instead of relying on packaged `config.json` defaults.

## State and browser security

- Pair URL view state (`mode=compose`, filters, modals) with `localStorage` draft persistence for forms, and verify full reload flows in Playwright.
- Keep strict Content Security Policy enabled in E2E tests (no `'unsafe-eval'`); pass arrow functions to Playwright `wait_for_function`.
- Pass any URL rendered in `href` through `TicketMarkdown.sanitizeUrl()`.

## Remote endpoint contracts

- Require a read-only live probe or a verified mock contract test before assuming a new remote Gitea or dictation endpoint shape.
- Test both happy paths and upstream error/timeout paths at the client and HTTP seams.

## Documentation

- Write all repository Markdown files in ASD-STE100 Simplified Technical English.
