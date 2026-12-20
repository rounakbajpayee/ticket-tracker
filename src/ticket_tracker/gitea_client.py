"""Gitea REST API v1 client for auto-discovery, issue intake, and triage."""

from __future__ import annotations

import re
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx

_TYPE_LABELS = ("new-idea", "bug", "feature")
_LABEL_COLORS = {
    "needs-triage": "d9822b",
    "needs-info": "d23f45",
    "ready-for-agent": "3e63dd",
    "ready-for-human": "0f7f57",
    "wontfix": "66666d",
    "bug": "d23f45",
    "feature": "3e63dd",
    "new-idea": "0f7f57",
}


class GiteaError(RuntimeError):
    """Raised when a Gitea API request fails."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


def _parse_age_hours(iso_ts: str | None, *, now: datetime | None = None) -> int:
    if not iso_ts:
        return 0
    try:
        created = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        ref = now or datetime.now(UTC)
        delta_h = int(max(0.0, (ref - created).total_seconds() // 3600))
        return delta_h
    except ValueError:
        return 0


def _detect_type(labels: list[str], type_labels: list[str] | tuple[str, ...] = _TYPE_LABELS) -> str:
    lower_map = {lbl.lower(): lbl for lbl in labels}
    # Check "new-idea" first if configured so ideas routed with extra tags keep new-idea type
    ordered = list(type_labels)
    if any(t.lower() == "new-idea" for t in ordered):
        ordered = [t for t in ordered if t.lower() == "new-idea"] + [
            t for t in ordered if t.lower() != "new-idea"
        ]
    for candidate in ordered:
        if candidate.lower() in lower_map:
            return candidate
    if "enhancement" in lower_map:
        for candidate in ordered:
            if candidate.lower() == "feature":
                return candidate
    for candidate in ordered:
        if candidate.lower() == "feature":
            return candidate
    return ordered[0] if ordered else "feature"


def _detect_triage(labels: list[str], triage_labels: list[str]) -> str:
    lower_map = {lbl.lower(): lbl for lbl in labels}
    for stage in triage_labels:
        if stage.lower() in lower_map:
            return stage
    return triage_labels[0] if triage_labels else "needs-triage"


class GiteaClient:
    """Thin Gitea API client with runtime repo and label discovery."""

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        auth_scheme: str = "token",
        owner: str = "auto",
        repo_discovery: str = "auto",
        repo_visibility_mode: str = "denylist",
        exclude_repos: list[str] | None = None,
        include_repos: list[str] | None = None,
        new_idea_repo: str = "ideas",
        type_labels: list[str] | None = None,
        triage_labels: list[str] | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_base = f"{self.base_url}/api/v1"
        self.token = token
        self.auth_scheme = auth_scheme
        self.owner = owner
        discovery = str(repo_discovery or "auto").strip().lower()
        self.repo_discovery = discovery if discovery in ("auto", "manual") else "auto"
        mode = str(repo_visibility_mode or "denylist").strip().lower()
        self.repo_visibility_mode = mode if mode in ("denylist", "allowlist") else "denylist"
        self.exclude_repos = {r.strip().lower() for r in (exclude_repos or []) if r.strip()}
        self.include_repos = {r.strip().lower() for r in (include_repos or []) if r.strip()}
        self.new_idea_repo = new_idea_repo
        self.type_labels = list(type_labels or ["bug", "feature", "new-idea"])
        self.triage_labels = list(
            triage_labels
            or ["needs-triage", "needs-info", "ready-for-agent", "ready-for-human", "wontfix"]
        )
        self._client = client or httpx.Client(timeout=httpx.Timeout(15.0, connect=5.0))

    def with_routing(
        self,
        *,
        base_url: str,
        owner: str = "auto",
        repo_discovery: str = "auto",
        repo_visibility_mode: str = "denylist",
        exclude_repos: list[str] | None = None,
        include_repos: list[str] | None = None,
        new_idea_repo: str = "ideas",
        type_labels: list[str] | None = None,
        triage_labels: list[str] | None = None,
    ) -> GiteaClient:
        """Return a new GiteaClient reusing this instance's HTTP transport and auth credentials."""
        return GiteaClient(
            base_url=base_url,
            token=self.token,
            auth_scheme=self.auth_scheme,
            owner=owner,
            repo_discovery=repo_discovery,
            repo_visibility_mode=repo_visibility_mode,
            exclude_repos=exclude_repos,
            include_repos=include_repos,
            new_idea_repo=new_idea_repo,
            type_labels=type_labels,
            triage_labels=triage_labels,
            client=self._client,
        )

    def probe_version(self, timeout: float = 4.0) -> dict[str, Any]:
        """Probe {base_url}/api/v1/version without sending any Authorization header."""
        started = time.perf_counter()
        url = f"{self.api_base}/version"
        try:
            resp = self._client.get(
                url,
                headers={"Accept": "application/json"},
                timeout=timeout,
            )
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

    def _headers(self) -> dict[str, str]:
        if not self.token:
            raise GiteaError("Gitea token is not configured", status_code=503)
        return {
            "Authorization": f"{self.auth_scheme} {self.token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        url = f"{self.api_base}{path}"
        try:
            resp = self._client.request(
                method,
                url,
                headers=self._headers(),
                params=params,
                json=json_body,
            )
        except httpx.HTTPError as exc:
            raise GiteaError(f"Gitea request failed: {exc}", status_code=503) from exc

        if resp.status_code >= 400:
            detail = resp.text.strip()[:240]
            raise GiteaError(
                f"Gitea HTTP {resp.status_code}: {detail or resp.reason_phrase}",
                status_code=502 if resp.status_code >= 500 else resp.status_code,
            )
        if not resp.content:
            return {}
        return resp.json()

    def discover_all_repos(self) -> list[dict[str, Any]]:
        """Auto-discover all accessible Gitea repos with issues enabled (before visibility filtering)."""
        repos: list[dict[str, Any]] = []
        page = 1
        while page <= 10:
            batch = self._request("GET", "/user/repos", params={"limit": 50, "page": page})
            if not isinstance(batch, list) or not batch:
                break
            for r in batch:
                if not r.get("has_issues", True):
                    continue
                full_name = str(r.get("full_name", ""))
                name = str(r.get("name", ""))
                owner_login = str((r.get("owner") or {}).get("login") or full_name.split("/")[0])
                if self.owner != "auto" and owner_login.lower() != self.owner.lower():
                    continue
                repos.append(
                    {
                        "full_name": full_name,
                        "owner": owner_login,
                        "name": name,
                        "html_url": r.get("html_url") or f"{self.base_url}/{full_name}",
                        "open_issues_count": int(r.get("open_issues_count") or 0),
                    }
                )
            if len(batch) < 50:
                break
            page += 1
        repos.sort(key=lambda item: item["name"].lower())
        return repos

    def filter_repos(self, all_repos: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Apply repo_discovery (manual -> include_repos only) and denylist/allowlist rules."""
        use_allowlist = self.repo_discovery == "manual" or self.repo_visibility_mode == "allowlist"
        visible: list[dict[str, Any]] = []
        for r in all_repos:
            full_lower = r["full_name"].lower()
            name_lower = r["name"].lower()
            if use_allowlist:
                if full_lower in self.include_repos or name_lower in self.include_repos:
                    visible.append(r)
            else:
                if full_lower not in self.exclude_repos and name_lower not in self.exclude_repos:
                    visible.append(r)
        return visible

    def discover_repos(self) -> list[dict[str, Any]]:
        """Auto-discover visible Gitea repos after applying denylist/allowlist rules."""
        return self.filter_repos(self.discover_all_repos())

    def load_state(self, *, now: datetime | None = None) -> dict[str, Any]:
        """Load unfiltered all_repos, visibility-filtered repos, and open issues in one repo pass."""
        all_repos = self.discover_all_repos()
        repos = self.filter_repos(all_repos)
        issues = self.list_open_issues(repos=repos, now=now)
        return {
            "repos": repos,
            "all_repos": all_repos,
            "issues": issues,
        }

    def _normalize_issue(
        self,
        issue: dict[str, Any],
        *,
        fallback_owner: str = "",
        fallback_repo: str = "",
        now: datetime | None = None,
    ) -> dict[str, Any]:
        repo_info = issue.get("repository") or {}
        full_name = str(repo_info.get("full_name") or "")
        if "/" in full_name:
            owner_name, repo_name = full_name.split("/", 1)
        else:
            owner_name = fallback_owner
            repo_name = str(repo_info.get("name") or fallback_repo)
            full_name = f"{owner_name}/{repo_name}".strip("/")

        raw_labels = [
            str(lbl.get("name", ""))
            for lbl in (issue.get("labels") or [])
            if lbl.get("name")
        ]
        number = int(issue["number"])
        triage = _detect_triage(raw_labels, self.triage_labels)
        issue_type = _detect_type(raw_labels, self.type_labels)
        html_url = str(
            issue.get("html_url") or f"{self.base_url}/{full_name}/issues/{number}"
        )

        return {
            "key": f"{full_name}#{number}",
            "id": number,
            "owner": owner_name,
            "repo": repo_name,
            "full_repo": full_name,
            "type": issue_type,
            "triage": triage,
            "labels": raw_labels,
            "ageHours": _parse_age_hours(issue.get("created_at"), now=now),
            "created_at": issue.get("created_at") or "",
            "updated_at": issue.get("updated_at") or "",
            "reporter": str((issue.get("user") or {}).get("login") or "unknown"),
            "title": str(issue.get("title") or ""),
            "description": str(issue.get("body") or ""),
            "html_url": html_url,
        }

    def list_open_issues(
        self,
        *,
        repos: list[dict[str, Any]] | None = None,
        now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch open issues across all discovered repositories."""
        discovered = repos if repos is not None else self.discover_repos()
        if not discovered:
            return []
        allowed_full_names = {r["full_name"].lower() for r in discovered}
        issues: list[dict[str, Any]] = []
        page = 1
        while page <= 20:
            params: dict[str, Any] = {
                "state": "open",
                "type": "issues",
                "limit": 50,
                "page": page,
            }
            if self.owner != "auto":
                params["owner"] = self.owner
            batch = self._request("GET", "/repos/issues/search", params=params)
            if not isinstance(batch, list) or not batch:
                break
            for item in batch:
                norm = self._normalize_issue(item, now=now)
                if allowed_full_names and norm["full_repo"].lower() not in allowed_full_names:
                    continue
                issues.append(norm)
            if len(batch) < 50:
                break
            page += 1
        return issues

    def _repo_label_map(self, owner: str, repo: str) -> dict[str, int]:
        q_owner = quote(owner, safe="")
        q_repo = quote(repo, safe="")
        rows = self._request("GET", f"/repos/{q_owner}/{q_repo}/labels", params={"limit": 50})
        mapping: dict[str, int] = {}
        if isinstance(rows, list):
            for lbl in rows:
                name = str(lbl.get("name", "")).strip()
                if name and "id" in lbl:
                    mapping[name.lower()] = int(lbl["id"])
        return mapping

    def _ensure_label_ids(self, owner: str, repo: str, names: list[str]) -> list[int]:
        q_owner = quote(owner, safe="")
        q_repo = quote(repo, safe="")
        label_map = self._repo_label_map(owner, repo)
        resolved: list[int] = []
        for name in names:
            clean = name.strip()
            if not clean:
                continue
            existing = label_map.get(clean.lower())
            if existing is not None:
                resolved.append(existing)
                continue
            try:
                created = self._request(
                    "POST",
                    f"/repos/{q_owner}/{q_repo}/labels",
                    json_body={
                        "name": clean,
                        "color": _LABEL_COLORS.get(clean.lower(), "3e63dd"),
                    },
                )
                if isinstance(created, dict) and "id" in created:
                    label_map[clean.lower()] = int(created["id"])
                    resolved.append(int(created["id"]))
            except GiteaError:
                # Token may not have label-creation rights on every repo; skip missing label gracefully.
                continue
        return resolved

    def _resolve_target_repo(self, repo_input: str, issue_type: str) -> tuple[str, str]:
        repos = self.discover_all_repos()
        target = self.new_idea_repo if issue_type == "new-idea" else repo_input.strip()
        if "/" in target:
            owner_part, repo_part = target.split("/", 1)
            for r in repos:
                if r["full_name"].lower() == target.lower():
                    return r["owner"], r["name"]
            return owner_part, repo_part
        for r in repos:
            if r["name"].lower() == target.lower():
                return r["owner"], r["name"]
        if self.owner != "auto":
            return self.owner, target
        raise GiteaError(f"Unknown repository: {target}", status_code=400)

    def create_issue(
        self,
        *,
        repo: str,
        issue_type: str,
        title: str,
        description: str,
        triage_label: str,
    ) -> dict[str, Any]:
        """Create an issue in Gitea, auto-routing new-idea to new_idea_repo."""
        clean_title = title.strip()
        if not clean_title:
            raise GiteaError("Title is required", status_code=400)

        type_map = {t.lower(): t for t in self.type_labels}
        norm_type = type_map.get(issue_type.strip().lower())
        if not norm_type:
            raise GiteaError(f"Invalid submission type: {issue_type}", status_code=400)

        norm_triage = triage_label.strip() or self.triage_labels[0]
        if norm_triage not in self.triage_labels:
            raise GiteaError(f"Invalid triage label: {triage_label}", status_code=400)

        owner, repo_name = self._resolve_target_repo(repo, norm_type)
        label_ids = self._ensure_label_ids(owner, repo_name, [norm_type, norm_triage])

        q_owner = quote(owner, safe="")
        q_repo = quote(repo_name, safe="")
        payload: dict[str, Any] = {
            "title": clean_title,
            "body": description.strip(),
        }
        if label_ids:
            payload["labels"] = label_ids

        created = self._request("POST", f"/repos/{q_owner}/{q_repo}/issues", json_body=payload)
        return self._normalize_issue(created, fallback_owner=owner, fallback_repo=repo_name)

    def set_triage_label(
        self,
        *,
        owner: str,
        repo: str,
        number: int,
        new_triage_label: str,
    ) -> dict[str, Any]:
        """Replace only the triage label on an issue while preserving other labels."""
        if not re.fullmatch(r"[A-Za-z0-9._-]+", owner) or not re.fullmatch(r"[A-Za-z0-9._-]+", repo):
            raise GiteaError("Invalid repository identifier", status_code=400)
        if new_triage_label not in self.triage_labels:
            raise GiteaError(f"Invalid triage label: {new_triage_label}", status_code=400)

        q_owner = quote(owner, safe="")
        q_repo = quote(repo, safe="")
        issue = self._request("GET", f"/repos/{q_owner}/{q_repo}/issues/{number}")
        triage_set = {s.lower() for s in self.triage_labels}

        kept_ids = [
            int(lbl["id"])
            for lbl in (issue.get("labels") or [])
            if lbl.get("id") is not None and str(lbl.get("name", "")).lower() not in triage_set
        ]
        target_ids = self._ensure_label_ids(owner, repo, [new_triage_label])
        merged_ids = list(dict.fromkeys([*kept_ids, *target_ids]))

        self._request(
            "PUT",
            f"/repos/{q_owner}/{q_repo}/issues/{number}/labels",
            json_body={"labels": merged_ids},
        )
        updated = self._request("GET", f"/repos/{q_owner}/{q_repo}/issues/{number}")
        return self._normalize_issue(updated, fallback_owner=owner, fallback_repo=repo)

    def close_issue(self, *, owner: str, repo: str, number: int) -> dict[str, Any]:
        """Close an issue in Gitea via PATCH state=closed."""
        if not re.fullmatch(r"[A-Za-z0-9._-]+", owner) or not re.fullmatch(r"[A-Za-z0-9._-]+", repo):
            raise GiteaError("Invalid repository identifier", status_code=400)

        q_owner = quote(owner, safe="")
        q_repo = quote(repo, safe="")
        closed = self._request(
            "PATCH",
            f"/repos/{q_owner}/{q_repo}/issues/{number}",
            json_body={"state": "closed"},
        )
        return self._normalize_issue(closed, fallback_owner=owner, fallback_repo=repo)
