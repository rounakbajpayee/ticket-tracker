# Contributing

Thanks for helping improve Ticket Tracker.

## Setup

```bash
pip install -e ".[dev]"
python -m playwright install chromium
git config core.hooksPath .githooks
```

## Checks (run before opening a pull request)

```bash
ruff check src tests app.py
mypy src app.py
python -m pytest -q tests
```

## Rules

- Keep changes small and focused. Add or update tests for every behavior change.
- Never commit secrets, real hostnames, or private IP addresses. Tests use `.example.test` names and RFC 5737 addresses (`198.51.100.0/24`). A test enforces this.
- Put new UI code in a `web/<module>.js` file. Do not grow `web/index.html`.
- Wire each new `config.json` field end to end: schema, backend use, Settings screen, and reset.
- Load no external CDNs, fonts, or scripts.

## Pull requests

Describe what changed and why. Link the issue. All checks must pass.
