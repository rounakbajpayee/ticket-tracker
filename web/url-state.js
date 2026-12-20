(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
  root.TicketUrlState = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const SORT_TO_URL = {
    stale_first: "stale_first",
    newest_first: "newest",
    oldest_first: "oldest",
    recently_updated: "updated"
  };

  const URL_TO_SORT = {
    stale_first: "stale_first",
    newest: "newest_first",
    newest_first: "newest_first",
    oldest: "oldest_first",
    oldest_first: "oldest_first",
    updated: "recently_updated",
    recently_updated: "recently_updated"
  };

  function readUrlState(search, allowedTypeLabels) {
    const params = new URLSearchParams(search || "");
    const rawIssue = (params.get("issue") || "").trim();
    const rawMode = (params.get("mode") || "").trim().toLowerCase();
    const mode = rawMode === "compose" ? "compose" : "inspect";
    const full = mode === "compose" && params.get("full") === "1";
    const desc = params.get("desc") === "1";
    const repo = (params.get("repo") || "").trim() || "all";
    const stage = (params.get("stage") || "").trim() || "all";
    const rawType = (params.get("type") || "").trim();
    const allowedTypes = new Set(
      Array.isArray(allowedTypeLabels) && allowedTypeLabels.length > 0
        ? allowedTypeLabels
        : ["bug", "feature", "new-idea"]
    );
    const type = allowedTypes.has(rawType) ? rawType : "all";
    const rawSort = (params.get("sort") || "").trim();
    const sort = URL_TO_SORT[rawSort] || null;
    const stale = params.get("stale") === "1";
    const q = params.get("q") || "";
    const rawView = (params.get("view") || "").trim().toLowerCase();
    const view = rawView === "detail" ? "detail" : "list";
    return {
      issue: rawIssue || null,
      mode,
      full,
      desc,
      repo,
      stage,
      type,
      sort,
      stale,
      q,
      view
    };
  }

  function buildUrlFromState(state, { defaultSort = "stale_first", isMobileViewport = false } = {}) {
    const params = new URLSearchParams();
    if (state.mode === "compose") {
      params.set("mode", "compose");
      if (state.composeFullscreen) {
        params.set("full", "1");
      }
    }
    if (state.issueExplicit && state.selectedKey) {
      params.set("issue", state.selectedKey);
    }
    if (state.descOpen && state.mode === "inspect" && state.selectedKey) {
      if (!params.has("issue")) params.set("issue", state.selectedKey);
      params.set("desc", "1");
    }
    if (state.repo && state.repo !== "all") {
      params.set("repo", state.repo);
    }
    if (state.triage && state.triage !== "all") {
      params.set("stage", state.triage);
    }
    if (state.type && state.type !== "all") {
      params.set("type", state.type);
    }
    if (state.sort && state.sort !== defaultSort) {
      params.set("sort", SORT_TO_URL[state.sort] || state.sort);
    }
    if (state.staleOnly) {
      params.set("stale", "1");
    }
    const trimmedQ = String(state.search || "").trim();
    if (trimmedQ) {
      params.set("q", trimmedQ);
    }
    if (state.mobileView === "detail" && isMobileViewport) {
      params.set("view", "detail");
    }
    const qs = params.toString();
    return qs ? `/?${qs}` : "/";
  }

  function syncUrlState(target, { push = false, suppress = false, win = window } = {}) {
    if (suppress) return false;
    const current = win.location.pathname + win.location.search;
    if (target === current) return false;
    if (push) {
      win.history.pushState({ tt: true }, "", target);
    } else {
      win.history.replaceState({ tt: true }, "", target);
    }
    return true;
  }

  function bindPopstate(handler, win = window) {
    win.addEventListener("popstate", handler);
    return () => win.removeEventListener("popstate", handler);
  }

  return {
    SORT_TO_URL,
    URL_TO_SORT,
    readUrlState,
    buildUrlFromState,
    syncUrlState,
    bindPopstate
  };
});
