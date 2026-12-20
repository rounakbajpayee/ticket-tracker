"""Fast deterministic static invariant tests for Ticket Tracker."""

from __future__ import annotations

import ast
import ipaddress
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = REPO_ROOT / "web"
SRC_DIR = REPO_ROOT / "src"
TESTS_DIR = REPO_ROOT / "tests"

_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_FORBIDDEN_NETS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("100.64.0.0/10"),
)
_FORBIDDEN_CDN_TOKENS = (
    "cdn.",
    "fonts.googleapis.com",
    "unpkg.com",
    "jsdelivr.net",
)


def _iter_web_text_files() -> list[Path]:
    files: list[Path] = []
    for path in sorted(WEB_DIR.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() in {".woff", ".woff2", ".ttf", ".otf", ".png", ".jpg", ".jpeg", ".ico"}:
            continue
        files.append(path)
    return files


def test_web_files_contain_no_private_ips_tailscale_or_personal_domains() -> None:
    """No file under web/ may embed RFC-1918 IPs, Tailscale CGNAT IPs, or personal domains."""
    violations: list[str] = []
    for path in _iter_web_text_files():
        rel = path.relative_to(REPO_ROOT).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        if "rounakbajpayee.com" in text.lower():
            violations.append(f"{rel}: contains hardcoded rounakbajpayee.com domain")
        for match in _IPV4_RE.findall(text):
            try:
                ip = ipaddress.IPv4Address(match)
            except ipaddress.AddressValueError:
                continue
            if any(ip in net for net in _FORBIDDEN_NETS):
                violations.append(f"{rel}: contains forbidden internal IP {match}")
    assert violations == [], "\n".join(violations)

    index_html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    assert "http://dictation-host:8790" in index_html
    assert "https://gitea.example.com" in index_html


def test_web_files_contain_no_external_cdn_urls() -> None:
    """No file under web/ may reference external CDNs."""
    violations: list[str] = []
    for path in _iter_web_text_files():
        rel = path.relative_to(REPO_ROOT).as_posix()
        lower = path.read_text(encoding="utf-8", errors="replace").lower()
        for token in _FORBIDDEN_CDN_TOKENS:
            if token in lower:
                violations.append(f"{rel}: contains forbidden CDN token {token!r}")
    assert violations == [], "\n".join(violations)


_PRIVATE_TEXT_TOKENS = (
    "rounakbajpayee",
    "edge-web",
    "edge_fleet",
    "c:\\rounak",
    "c:/rounak",
)
_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bgta_[a-z0-9]{30,}"),
    re.compile(r"(?:CLIENT_SECRET|ENCRYPTION_KEY)\s*=\s*[A-Za-z0-9_\-]{24,}"),
)
_SKIP_SUFFIXES = {".woff", ".woff2", ".ttf", ".otf", ".png", ".jpg", ".jpeg", ".ico", ".pyc"}
# Negative security fixtures that must keep link-local and CGNAT-looking inputs.
_IP_ALLOWED_FILES = {"tests/test_invariants.py", "tests/test_config.py", "tests/test_api.py"}


def _tracked_text_files() -> list[Path]:
    import subprocess
    import sys

    kwargs: dict[str, object] = {"capture_output": True, "text": True, "check": True, "cwd": REPO_ROOT}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    out = subprocess.run(["git", "ls-files"], **kwargs).stdout  # type: ignore[call-overload]
    files = [REPO_ROOT / line for line in out.splitlines() if line.strip()]
    return [p for p in files if p.is_file() and p.suffix.lower() not in _SKIP_SUFFIXES]


def test_repository_contains_no_private_hosts_paths_ips_or_secrets() -> None:
    """Every tracked file must be safe to publish: no homelab names, private IPs, or credentials."""
    violations: list[str] = []
    for path in _tracked_text_files():
        rel = path.relative_to(REPO_ROOT).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        lower = text.lower()
        if rel != "tests/test_invariants.py":
            for token in _PRIVATE_TEXT_TOKENS:
                if token in lower:
                    violations.append(f"{rel}: contains private token {token!r}")
        for pattern in _SECRET_PATTERNS:
            if rel != "tests/test_invariants.py" and pattern.search(text):
                violations.append(f"{rel}: matches secret pattern {pattern.pattern!r}")
        if rel in _IP_ALLOWED_FILES:
            continue
        for match in _IPV4_RE.findall(text):
            try:
                ip = ipaddress.IPv4Address(match)
            except ipaddress.AddressValueError:
                continue
            if any(ip in net for net in _FORBIDDEN_NETS):
                violations.append(f"{rel}: contains private IP {match}")
    assert violations == [], "\n".join(violations)


def _node_mentions_create_no_window(node: ast.AST) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Attribute) and child.attr == "CREATE_NO_WINDOW":
            return True
        if isinstance(child, ast.Name) and child.id == "CREATE_NO_WINDOW":
            return True
    return False


def _is_subprocess_call(node: ast.Call) -> bool:
    func = node.func
    return (
        isinstance(func, ast.Attribute)
        and isinstance(func.value, ast.Name)
        and func.value.id == "subprocess"
        and func.attr in {"run", "Popen"}
    )


def _call_has_create_no_window_guard(call: ast.Call, scope_node: ast.AST) -> bool:
    for kw in call.keywords:
        if kw.arg == "creationflags" and _node_mentions_create_no_window(kw.value):
            return True
        if kw.arg is None and _node_mentions_create_no_window(scope_node):
            return True
    return False


def test_no_subprocess_calls_without_create_no_window_guard() -> None:
    """Hard-Lock 4: every subprocess.run or subprocess.Popen call in src/ or tests/ must guard CREATE_NO_WINDOW."""
    violations: list[str] = []
    for root in (SRC_DIR, TESTS_DIR):
        for py_file in sorted(root.rglob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            rel = py_file.relative_to(REPO_ROOT).as_posix()

            # Map each Call to its innermost FunctionDef/AsyncFunctionDef or Module
            parents: dict[ast.AST, ast.AST] = {}
            for parent in ast.walk(tree):
                for child in ast.iter_child_nodes(parent):
                    parents[child] = parent

            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or not _is_subprocess_call(node):
                    continue
                scope: ast.AST = node
                while scope in parents and not isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)):
                    scope = parents[scope]
                if not _call_has_create_no_window_guard(node, scope):
                    violations.append(
                        f"{rel}:{node.lineno}: subprocess.{node.func.attr} missing CREATE_NO_WINDOW guard"
                    )
    assert violations == [], "\n".join(violations)


def test_index_loads_modular_static_assets_and_keeps_theme_loader_inline() -> None:
    """web/index.html must load modular /static/ assets and keep only the pre-paint theme loader inline in <head>."""
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    assert '<link rel="stylesheet" href="/static/styles.css" />' in html
    assert '<style id="ui-config-vars"></style>' in html
    assert '<script src="/static/markdown.js"></script>' in html
    assert '<script src="/static/url-state.js"></script>' in html
    assert '<script src="/static/dictation.js"></script>' in html
    assert '<script src="/static/settings.js"></script>' in html

    head_section = html.split("</head>", 1)[0]
    assert 'localStorage.getItem("ticket_tracker_theme")' in head_section
    assert "<style>" not in head_section
