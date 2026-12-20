(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
  root.TicketSettings = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const PALETTE_TOKENS = [
    { key: "page", label: "Page background" },
    { key: "card", label: "Card surface" },
    { key: "soft", label: "Soft surface" },
    { key: "ink", label: "Primary ink" },
    { key: "ink2", label: "Secondary ink" },
    { key: "muted", label: "Muted ink" },
    { key: "accent", label: "Accent" },
    { key: "down", label: "Danger / down" },
    { key: "warn", label: "Warning / stale" },
    { key: "live", label: "Success / live" }
  ];

  const THEME_PRESETS = [
    {
      id: "quiet-cobalt",
      name: "Quiet Cobalt",
      light: { page: "#f8f8f6", card: "#ffffff", soft: "#f1f1ef", ink: "#17171a", ink2: "#48484d", muted: "#5f5f66", accent: "#3e63dd", down: "#c9333a", warn: "#c98a00", live: "#12a150" },
      dark: { page: "#0b0b0d", card: "#141417", soft: "#1c1c20", ink: "#f3f3f5", ink2: "#c4c4ca", muted: "#94949d", accent: "#7b96ff", down: "#ff757a", warn: "#f6b100", live: "#34c48b" }
    },
    {
      id: "warm-paper",
      name: "Warm Paper",
      light: { page: "#f7f4ee", card: "#fffdf9", soft: "#efeae0", ink: "#1f1c18", ink2: "#524a40", muted: "#72685b", accent: "#b45309", down: "#c53030", warn: "#b7791f", live: "#2f855a" },
      dark: { page: "#141210", card: "#1c1916", soft: "#26221e", ink: "#f5efe6", ink2: "#c9bfb2", muted: "#9c9082", accent: "#e59a4a", down: "#f87171", warn: "#eab308", live: "#4ade80" }
    },
    {
      id: "slate",
      name: "Slate",
      light: { page: "#f1f5f9", card: "#ffffff", soft: "#e2e8f0", ink: "#0f172a", ink2: "#334155", muted: "#64748b", accent: "#0284c7", down: "#dc2626", warn: "#d97706", live: "#059669" },
      dark: { page: "#090e1a", card: "#111827", soft: "#1e293b", ink: "#f8fafc", ink2: "#cbd5e1", muted: "#94a3b8", accent: "#38bdf8", down: "#f87171", warn: "#fbbf24", live: "#34d399" }
    },
    {
      id: "high-contrast",
      name: "High Contrast",
      light: { page: "#ffffff", card: "#ffffff", soft: "#ededed", ink: "#000000", ink2: "#1a1a1a", muted: "#404040", accent: "#0044cc", down: "#b80000", warn: "#8a5300", live: "#006b2b" },
      dark: { page: "#000000", card: "#0a0a0a", soft: "#171717", ink: "#ffffff", ink2: "#e5e5e5", muted: "#b3b3b3", accent: "#66a3ff", down: "#ff6b6b", warn: "#ffd166", live: "#4ee68a" }
    }
  ];

  function cloneJson(obj) {
    return JSON.parse(JSON.stringify(obj));
  }

  function parseCsvList(raw) {
    const out = [];
    const seen = new Set();
    String(raw || "").split(",").forEach(part => {
      const clean = part.trim();
      if (clean && !seen.has(clean.toLowerCase())) {
        seen.add(clean.toLowerCase());
        out.push(clean);
      }
    });
    return out;
  }

  function formatApiErrorDetail(detail, fallback) {
    if (!detail) return fallback;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail.map(item => {
        const loc = Array.isArray(item.loc) ? item.loc.join(".") : "";
        const msg = item.msg || "Invalid value";
        return loc ? `${loc}: ${msg}` : msg;
      }).join(" · ");
    }
    return fallback;
  }

  function normalizeDraftFromConfig(cfg, dictationUrl) {
    const base = cloneJson(cfg || {});
    const defaultLight = THEME_PRESETS[0].light;
    const defaultDark = THEME_PRESETS[0].dark;
    const routing = base.routing || {};
    const behavior = base.behavior || {};
    const auth = base.auth || {};
    const branding = base.branding || {};
    const typo = base.typography || {};
    const palettes = base.palettes || {};
    const voiceProv = behavior.voice_provider || (behavior.enable_voice === false ? "disabled" : "dictation_core");

    return {
      branding: {
        title: String(branding.title ?? "Ticket Tracker"),
        subtitle: String(branding.subtitle ?? "Gitea"),
        default_theme: branding.default_theme === "dark" ? "dark" : "light"
      },
      typography: {
        font_sans: String(typo.font_sans ?? "Figtree"),
        font_mono: String(typo.font_mono ?? "ui-monospace, SFMono-Regular, Menlo, monospace"),
        base_font_size_px: Number(typo.base_font_size_px ?? 14),
        density: typo.density === "comfortable" ? "comfortable" : "compact",
        radius_px: Number(typo.radius_px ?? 10)
      },
      palettes: {
        light: { ...defaultLight, ...(palettes.light || {}) },
        dark: { ...defaultDark, ...(palettes.dark || {}) }
      },
      behavior: {
        monitor_default_open: {
          desktop: behavior.monitor_default_open?.desktop !== false,
          mobile: Boolean(behavior.monitor_default_open?.mobile)
        },
        stale_hours: (behavior.stale_hours && typeof behavior.stale_hours === "object")
          ? { ...behavior.stale_hours }
          : { "needs-triage": 48, "needs-info": 72 },
        default_sort: ["stale_first", "newest", "oldest", "updated"].includes(behavior.default_sort) ? behavior.default_sort : "stale_first",
        default_repo_filter: String(behavior.default_repo_filter || "all"),
        auto_refresh_seconds: [0, 30, 60, 300].includes(Number(behavior.auto_refresh_seconds)) ? Number(behavior.auto_refresh_seconds) : 0,
        default_ticket_type: String(behavior.default_ticket_type || "bug"),
        default_triage_label: String(behavior.default_triage_label || "needs-triage"),
        compose_default_fullscreen: behavior.compose_default_fullscreen !== false,
        enable_duplicate_warning: behavior.enable_duplicate_warning !== false,
        voice_provider: voiceProv,
        enable_voice: voiceProv !== "disabled"
      },
      auth: {
        mode: auth.mode === "token" ? "token" : "oauth",
        provider: "gitea",
        scopes: Array.isArray(auth.scopes) && auth.scopes.length ? [...auth.scopes] : ["read:user", "read:repository", "write:issue"],
        session_ttl_hours: Number(auth.session_ttl_hours ?? 168)
      },
      routing: {
        gitea_url: String(routing.gitea_url || ""),
        owner: String(routing.owner || "auto"),
        repo_discovery: routing.repo_discovery === "manual" ? "manual" : "auto",
        repo_visibility_mode: routing.repo_visibility_mode === "allowlist" ? "allowlist" : "denylist",
        exclude_repos: Array.isArray(routing.exclude_repos) ? [...routing.exclude_repos] : [],
        include_repos: Array.isArray(routing.include_repos) ? [...routing.include_repos] : [],
        new_idea_repo: String(routing.new_idea_repo || "ideas"),
        type_labels: Array.isArray(routing.type_labels) && routing.type_labels.length ? [...routing.type_labels] : ["bug", "feature", "new-idea"],
        triage_labels: Array.isArray(routing.triage_labels) && routing.triage_labels.length ? [...routing.triage_labels] : ["needs-triage", "needs-info", "ready-for-agent", "ready-for-human", "wontfix"],
        dictation_core_url: String(dictationUrl ?? routing.dictation_core_url ?? "")
      }
    };
  }

  function createController({
    state,
    el,
    escapeHtml,
    applyVisualConfig,
    applyConfig,
    defaultRepoFilter,
    fetchState,
    syncUrlState,
    showAuthGate,
    showToast,
    loadMicDevices
  }) {
    function isSettingsDirty() {
      if (!state.settingsDraft) return false;
      return JSON.stringify(state.settingsDraft) !== state.settingsInitialJson;
    }

    function syncSettingsDirtyUI() {
      const dirty = isSettingsDirty();
      el.settingsDirtyPill.hidden = !dirty;
      if (!dirty) {
        el.settingsUnsavedBar.hidden = true;
      }
    }

    function setSettingsTab(tabName) {
      state.settingsTab = tabName;
      el.settingsDialog.querySelectorAll("[data-settings-tab]").forEach(btn => {
        btn.setAttribute("aria-selected", String(btn.dataset.settingsTab === tabName));
      });
      el.settingsDialog.querySelectorAll("[data-settings-pane]").forEach(pane => {
        pane.hidden = pane.dataset.settingsPane !== tabName;
      });
    }

    function usesAllowlistInDraft(routing) {
      return routing.repo_discovery === "manual" || routing.repo_visibility_mode === "allowlist";
    }

    function isRepoCheckedInDraft(repo) {
      const routing = state.settingsDraft.routing;
      const nameLower = repo.name.toLowerCase();
      const fullLower = repo.full_name.toLowerCase();
      if (usesAllowlistInDraft(routing)) {
        const inc = new Set(routing.include_repos.map(x => x.toLowerCase()));
        return inc.has(nameLower) || inc.has(fullLower);
      }
      const exc = new Set(routing.exclude_repos.map(x => x.toLowerCase()));
      return !exc.has(nameLower) && !exc.has(fullLower);
    }

    function renderSettingsRepoChecklist() {
      const d = state.settingsDraft;
      if (!d) return;
      const all = state.allRepos.length ? state.allRepos : state.repos;
      const mode = d.routing.repo_visibility_mode;
      el.settingsVisModeGroup.querySelectorAll("[data-vis-mode]").forEach(btn => {
        btn.setAttribute("aria-pressed", String(btn.dataset.visMode === mode));
      });
      el.settingsVisModeHelp.textContent = d.routing.repo_discovery === "manual"
        ? "Manual discovery active: only repositories checked below appear in the dashboard."
        : (mode === "allowlist"
          ? "Only repositories checked below appear in the dashboard."
          : "New Gitea repositories appear automatically unless unchecked below.");

      const visibleCount = all.filter(isRepoCheckedInDraft).length;
      el.settingsRepoVisSummary.textContent = `${visibleCount} of ${all.length} visible`;

      const q = state.settingsRepoSearch.trim().toLowerCase();
      const shown = q
        ? all.filter(r => r.name.toLowerCase().includes(q) || r.full_name.toLowerCase().includes(q))
        : all;

      if (shown.length === 0) {
        el.settingsRepoChecklist.innerHTML = `<div class="muted-meta" style="padding:12px; text-align:center;">No repositories match.</div>`;
        return;
      }
      el.settingsRepoChecklist.innerHTML = shown.map(repo => {
        const checked = isRepoCheckedInDraft(repo);
        const count = Number(repo.open_issues_count || 0);
        return `
          <label class="repo-check-item">
            <span class="repo-check-left">
              <input type="checkbox" data-repo-toggle="${escapeHtml(repo.name)}" data-repo-full="${escapeHtml(repo.full_name)}" ${checked ? "checked" : ""} />
              <span style="min-width:0; display:grid;">
                <span class="repo-check-name">${escapeHtml(repo.name)}</span>
                <span class="repo-check-full mono-code">${escapeHtml(repo.full_name)}</span>
              </span>
            </span>
            <span class="chip num">${count} open</span>
          </label>`;
      }).join("");
    }

    function renderSettingsDynamicDropdowns() {
      const d = state.settingsDraft;
      if (!d) return;
      const all = state.allRepos.length ? state.allRepos : state.repos;
      const repoNames = all.map(r => r.name);
      if (d.routing.new_idea_repo && !repoNames.includes(d.routing.new_idea_repo)) {
        repoNames.unshift(d.routing.new_idea_repo);
      }
      el.cfgNewIdeaRepo.innerHTML = repoNames.map(r =>
        `<option value="${escapeHtml(r)}">${escapeHtml(r)}</option>`
      ).join("");
      el.cfgNewIdeaRepo.value = d.routing.new_idea_repo;

      const filterRepos = ["all", ...all.map(r => r.name)];
      if (d.behavior.default_repo_filter && !filterRepos.includes(d.behavior.default_repo_filter)) {
        filterRepos.push(d.behavior.default_repo_filter);
      }
      el.cfgDefaultRepoFilter.innerHTML = filterRepos.map(r =>
        `<option value="${escapeHtml(r)}">${r === "all" ? "All repos" : escapeHtml(r)}</option>`
      ).join("");
      el.cfgDefaultRepoFilter.value = d.behavior.default_repo_filter || "all";

      const types = d.routing.type_labels;
      el.cfgDefaultTicketType.innerHTML = types.map(t =>
        `<option value="${escapeHtml(t)}">${escapeHtml(t)}</option>`
      ).join("");
      if (!types.includes(d.behavior.default_ticket_type) && types.length > 0) {
        d.behavior.default_ticket_type = types[0];
      }
      el.cfgDefaultTicketType.value = d.behavior.default_ticket_type;

      const stages = d.routing.triage_labels;
      el.cfgDefaultTriageLabel.innerHTML = stages.map(s =>
        `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`
      ).join("");
      if (!stages.includes(d.behavior.default_triage_label) && stages.length > 0) {
        d.behavior.default_triage_label = stages[0];
      }
      el.cfgDefaultTriageLabel.value = d.behavior.default_triage_label;

      el.settingsStaleGrid.innerHTML = stages.map(stage => {
        const val = d.behavior.stale_hours[stage] ?? "";
        return `
          <label class="stale-row">
            <span class="mono-code" style="overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">${escapeHtml(stage)}</span>
            <input class="input-ctl num" type="number" min="1" max="8760" step="1" placeholder="Off" data-stale-stage="${escapeHtml(stage)}" value="${escapeHtml(val)}" />
          </label>`;
      }).join("");
    }

    function renderSettingsAppearancePalettes() {
      const d = state.settingsDraft;
      if (!d) return;
      const activePresetId = THEME_PRESETS.find(p =>
        PALETTE_TOKENS.every(t =>
          (d.palettes.light[t.key] || "").toLowerCase() === p.light[t.key] &&
          (d.palettes.dark[t.key] || "").toLowerCase() === p.dark[t.key]
        )
      )?.id || "";

      el.settingsPresetGrid.innerHTML = THEME_PRESETS.map(p => `
        <button type="button" class="preset-btn ${activePresetId === p.id ? "is-active" : ""}" data-theme-preset="${p.id}">
          <span class="preset-swatches" aria-hidden="true">
            <span class="preset-dot" style="background:${p.light.page};"></span>
            <span class="preset-dot" style="background:${p.light.accent};"></span>
            <span class="preset-dot" style="background:${p.dark.page};"></span>
            <span class="preset-dot" style="background:${p.dark.accent};"></span>
          </span>
          <span class="preset-name">${escapeHtml(p.name)}</span>
        </button>
      `).join("");

      const renderModeTokens = (mode) => PALETTE_TOKENS.map(tok => {
        const rawVal = String(d.palettes[mode][tok.key] || "#000000");
        const swatchVal = /^#[0-9a-f]{6}$/i.test(rawVal) ? rawVal : "#000000";
        return `
          <div class="color-token-row">
            <input class="color-swatch-input" type="color" data-pal-mode="${mode}" data-pal-key="${tok.key}" data-pal-kind="swatch" value="${escapeHtml(swatchVal)}" aria-label="${escapeHtml(mode)} ${escapeHtml(tok.label)} color picker" />
            <span style="font-size:12.5px; color:var(--color-ink-2); overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">${escapeHtml(tok.label)}</span>
            <input class="color-hex-input" type="text" maxlength="7" data-pal-mode="${mode}" data-pal-key="${tok.key}" data-pal-kind="hex" value="${escapeHtml(rawVal)}" aria-label="${escapeHtml(mode)} ${escapeHtml(tok.label)} hex" />
          </div>`;
      }).join("");

      el.settingsPaletteLight.innerHTML = renderModeTokens("light");
      el.settingsPaletteDark.innerHTML = renderModeTokens("dark");
    }

    function renderSettingsDiagnostics() {
      const diag = state.settingsDiagnostics;
      if (!diag) {
        el.settingsDiagGrid.innerHTML = `<div class="diag-row"><div class="diag-key">Status</div><div class="diag-val muted-meta">Loading diagnostics…</div></div>`;
        return;
      }
      const rows = [
        ["Signed-in user", diag.user ? `${diag.user.login}${diag.user.name ? ` (${diag.user.name})` : ""}` : "—"],
        ["Auth mode", diag.auth_mode || "—"],
        ["Granted scopes", Array.isArray(diag.scopes) && diag.scopes.length ? diag.scopes.join(", ") : "—"],
        ["Session expires (UTC)", diag.session_expires_at || "N/A (token mode)"],
        ["Active config path", `${diag.config_path || "—"}${diag.config_override_active ? " (override active)" : ""}`],
        ["OAuth credentials", diag.oauth_configured ? "Configured" : "Not configured"],
        ["Voice HMAC key", diag.voice_key_configured ? "Configured" : "Not configured"],
        ["Gitea URL", diag.gitea_url || "—"],
        ["Dictation Core URL", diag.dictation_core_url || "—"]
      ];
      el.settingsDiagGrid.innerHTML = rows.map(([k, v]) => `
        <div class="diag-row">
          <div class="diag-key">${escapeHtml(k)}</div>
          <div class="diag-val mono-code">${escapeHtml(v)}</div>
        </div>
      `).join("");
    }

    function renderSettingsForm() {
      const d = state.settingsDraft;
      if (!d) return;
      renderSettingsRepoChecklist();
      el.cfgGiteaUrl.value = d.routing.gitea_url;
      el.cfgOwner.value = d.routing.owner;
      el.cfgRepoDiscovery.value = d.routing.repo_discovery;
      el.cfgTypeLabels.value = d.routing.type_labels.join(", ");
      el.cfgTriageLabels.value = d.routing.triage_labels.join(", ");

      renderSettingsDynamicDropdowns();
      el.cfgComposeFullscreen.checked = Boolean(d.behavior.compose_default_fullscreen);
      el.cfgDuplicateWarning.checked = Boolean(d.behavior.enable_duplicate_warning);
      el.cfgDefaultSort.value = d.behavior.default_sort;
      el.cfgAutoRefresh.value = String(d.behavior.auto_refresh_seconds);
      el.cfgMonitorDesktop.checked = Boolean(d.behavior.monitor_default_open.desktop);
      el.cfgMonitorMobile.checked = Boolean(d.behavior.monitor_default_open.mobile);

      el.cfgVoiceProvider.value = d.behavior.voice_provider;
      el.cfgDictationUrl.value = d.routing.dictation_core_url;

      el.cfgBrandTitle.value = d.branding.title;
      el.cfgBrandSubtitle.value = d.branding.subtitle;
      el.cfgDefaultTheme.value = d.branding.default_theme;
      el.cfgDensity.value = d.typography.density;
      el.cfgFontSans.value = d.typography.font_sans;
      el.cfgFontMono.value = d.typography.font_mono;
      el.cfgFontSize.value = String(d.typography.base_font_size_px);
      el.cfgRadiusPx.value = String(d.typography.radius_px);
      renderSettingsAppearancePalettes();

      el.cfgAuthMode.value = d.auth.mode;
      el.cfgAuthProvider.value = d.auth.provider;
      el.cfgAuthScopes.value = d.auth.scopes.join(", ");
      el.cfgAuthTtl.value = String(d.auth.session_ttl_hours);

      renderSettingsDiagnostics();
      syncSettingsDirtyUI();
    }

    async function openSettings() {
      const openSeq = ++state.settingsOpenSeq;
      state.confirmReset = false;
      state.dictationUrlDirty = false;
      state.settingsDiagnosticsLoading = true;
      el.settingsResetBtn.textContent = "Reset to defaults";
      el.settingsResetBtn.classList.remove("is-confirm");
      el.settingsError.hidden = true;
      el.settingsUnsavedBar.hidden = true;
      el.settingsDictationProbe.hidden = true;
      el.settingsDiagProbeStatus.hidden = true;
      state.settingsRepoSearch = "";
      el.settingsRepoFilter.value = "";

      const prevDictUrl = state.settingsDiagnostics?.dictation_core_url || "";
      state.settingsDiagnostics = null;
      state.settingsDraft = normalizeDraftFromConfig(state.config, prevDictUrl);
      state.settingsInitialJson = JSON.stringify(state.settingsDraft);
      el.settingsSaveBtn.disabled = true;
      el.settingsSaveCloseBtn.disabled = true;

      setSettingsTab("routing");
      renderSettingsForm();
      if (!el.settingsDialog.open) {
        el.settingsDialog.showModal();
      }
      loadMicDevices();

      try {
        const res = await fetch("/api/settings/diagnostics");
        if (openSeq !== state.settingsOpenSeq || !state.settingsDraft) return;
        if (res.status === 401) {
          discardAndCloseSettings();
          showAuthGate("Session expired — sign in again.");
          return;
        }
        if (res.ok) {
          const diag = await res.json();
          if (openSeq !== state.settingsOpenSeq || !state.settingsDraft) return;
          state.settingsDiagnostics = diag;
          if (diag.dictation_core_url) {
            try {
              const baseline = JSON.parse(state.settingsInitialJson);
              baseline.routing.dictation_core_url = diag.dictation_core_url;
              state.settingsInitialJson = JSON.stringify(baseline);
            } catch (_) {}
            if (!state.dictationUrlDirty) {
              state.settingsDraft.routing.dictation_core_url = diag.dictation_core_url;
              el.cfgDictationUrl.value = diag.dictation_core_url;
            }
          }
          renderSettingsDiagnostics();
          syncSettingsDirtyUI();
        }
      } catch (_) {
      } finally {
        if (openSeq === state.settingsOpenSeq) {
          state.settingsDiagnosticsLoading = false;
          el.settingsSaveBtn.disabled = state.settingsSaving;
          el.settingsSaveCloseBtn.disabled = state.settingsSaving;
        }
      }
    }

    function discardAndCloseSettings() {
      state.settingsOpenSeq++;
      state.settingsDiagnosticsLoading = false;
      state.dictationUrlDirty = false;
      el.settingsSaveBtn.disabled = false;
      el.settingsSaveCloseBtn.disabled = false;
      el.settingsUnsavedBar.hidden = true;
      el.settingsError.hidden = true;
      state.confirmReset = false;
      el.settingsResetBtn.textContent = "Reset to defaults";
      el.settingsResetBtn.classList.remove("is-confirm");
      if (state.config) {
        applyVisualConfig(state.config);
      }
      state.settingsDraft = null;
      if (el.settingsDialog.open) {
        el.settingsDialog.close();
      }
    }

    function requestCloseSettings() {
      if (isSettingsDirty()) {
        el.settingsUnsavedBar.hidden = false;
        el.settingsKeepEditingBtn.focus();
        return false;
      }
      discardAndCloseSettings();
      return true;
    }

    async function saveSettings(payloadOverride = null) {
      if (state.settingsSaving || (!payloadOverride && state.settingsDiagnosticsLoading)) return false;
      const payload = payloadOverride || state.settingsDraft;
      if (!payload) return false;

      const bodyToSend = cloneJson(payload);
      if (
        !payloadOverride &&
        !state.dictationUrlDirty &&
        bodyToSend.routing &&
        !String(bodyToSend.routing.dictation_core_url || "").trim()
      ) {
        delete bodyToSend.routing.dictation_core_url;
      }

      state.settingsSaving = true;
      el.settingsSaveBtn.disabled = true;
      el.settingsSaveCloseBtn.disabled = true;
      el.settingsSaveBtn.textContent = "Saving…";
      el.settingsError.hidden = true;

      try {
        const res = await fetch("/api/config", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(bodyToSend)
        });
        if (res.status === 401) {
          discardAndCloseSettings();
          showAuthGate("Session expired — sign in again.");
          return false;
        }
        const data = await res.json();
        if (!res.ok) {
          throw new Error(formatApiErrorDetail(data.detail, `HTTP ${res.status}`));
        }

        applyConfig(data, { fromSettingsSave: true });
        const nextDefRepo = defaultRepoFilter();
        if (!state.repoExplicit) {
          state.repo = nextDefRepo;
        }
        state.dictationUrlDirty = false;
        state.settingsInitialJson = JSON.stringify(state.settingsDraft);
        state.settingsDraft = null;
        el.settingsUnsavedBar.hidden = true;
        if (el.settingsDialog.open) {
          el.settingsDialog.close();
        }
        await fetchState(true);
        syncUrlState({ push: false });
        showToast("Settings saved and applied");
        return true;
      } catch (err) {
        el.settingsErrorText.textContent = err.message || "Failed to save settings";
        el.settingsError.hidden = false;
        return false;
      } finally {
        state.settingsSaving = false;
        el.settingsSaveBtn.disabled = state.settingsDiagnosticsLoading;
        el.settingsSaveCloseBtn.disabled = state.settingsDiagnosticsLoading;
        el.settingsSaveBtn.textContent = "Save changes";
      }
    }

    async function resetSettingsToDefaults() {
      if (state.settingsSaving) return;
      state.settingsSaving = true;
      el.settingsResetBtn.disabled = true;
      el.settingsError.hidden = true;
      try {
        const res = await fetch("/api/config/reset", { method: "POST" });
        if (res.status === 401) {
          discardAndCloseSettings();
          showAuthGate("Session expired — sign in again.");
          return;
        }
        const data = await res.json();
        if (!res.ok) {
          throw new Error(formatApiErrorDetail(data.detail, `HTTP ${res.status}`));
        }
        state.confirmReset = false;
        el.settingsResetBtn.textContent = "Reset to defaults";
        el.settingsResetBtn.classList.remove("is-confirm");
        applyConfig(data, { fromSettingsSave: true });
        state.settingsDraft = null;
        el.settingsUnsavedBar.hidden = true;
        if (el.settingsDialog.open) {
          el.settingsDialog.close();
        }
        await fetchState(true);
        showToast("Settings reset to defaults");
      } catch (err) {
        el.settingsErrorText.textContent = err.message || "Reset failed";
        el.settingsError.hidden = false;
      } finally {
        state.settingsSaving = false;
        el.settingsResetBtn.disabled = false;
      }
    }

    function exportSettingsJson() {
      const exportObj = state.settingsDraft
        ? cloneJson(state.settingsDraft)
        : normalizeDraftFromConfig(state.config, state.settingsDiagnostics?.dictation_core_url);
      const blob = new Blob([JSON.stringify(exportObj, null, 2) + "\n"], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "config.json";
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      showToast("Exported config.json");
    }

    async function runDictationProbe(targetEl, urlVal) {
      targetEl.hidden = false;
      targetEl.className = "probe-status";
      targetEl.textContent = "Testing dictation connection…";
      try {
        const cleanUrl = String(urlVal || "").trim();
        const res = await fetch("/api/settings/test-dictation", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(cleanUrl ? { url: cleanUrl } : {})
        });
        const data = await res.json();
        if (!res.ok) {
          throw new Error(formatApiErrorDetail(data.detail, `HTTP ${res.status}`));
        }
        targetEl.className = `probe-status ${data.ok ? "is-ok" : "is-err"}`;
        targetEl.textContent = data.ok
          ? `Dictation Core OK (HTTP ${data.status_code} · ${data.latency_ms}ms)`
          : `Dictation Core failed: ${data.detail} (${data.latency_ms}ms)`;
      } catch (err) {
        targetEl.className = "probe-status is-err";
        targetEl.textContent = `Dictation probe error: ${err.message}`;
      }
    }

    async function runDiagnosticsProbe() {
      el.settingsDiagProbeStatus.hidden = false;
      el.settingsDiagProbeStatus.className = "probe-status";
      el.settingsDiagProbeStatus.textContent = "Probing Gitea…";
      try {
        const res = await fetch("/api/settings/diagnostics?probe=1");
        const data = await res.json();
        if (!res.ok) throw new Error(formatApiErrorDetail(data.detail, `HTTP ${res.status}`));
        state.settingsDiagnostics = data;
        renderSettingsDiagnostics();
        const gp = data.probes?.gitea;
        if (gp) {
          el.settingsDiagProbeStatus.className = `probe-status ${gp.ok ? "is-ok" : "is-err"}`;
          el.settingsDiagProbeStatus.textContent = gp.ok
            ? `Gitea OK (HTTP ${gp.status_code} · ${gp.latency_ms}ms)`
            : `Gitea probe failed: ${gp.detail} (${gp.latency_ms}ms)`;
        }
      } catch (err) {
        el.settingsDiagProbeStatus.className = "probe-status is-err";
        el.settingsDiagProbeStatus.textContent = `Gitea probe error: ${err.message}`;
      }
    }

    function updateAppearanceLive() {
      if (!state.settingsDraft) return;
      applyVisualConfig(state.settingsDraft);
      syncSettingsDirtyUI();
    }

    function onPaletteInput(e) {
      const inp = e.target.closest("[data-pal-mode]");
      if (!inp || !state.settingsDraft) return;
      const { palMode, palKey, palKind } = inp.dataset;
      const val = inp.value.trim();
      state.settingsDraft.palettes[palMode][palKey] = val;
      const container = palMode === "light" ? el.settingsPaletteLight : el.settingsPaletteDark;
      if (palKind === "swatch") {
        const hexEl = container.querySelector(`[data-pal-key="${palKey}"][data-pal-kind="hex"]`);
        if (hexEl) hexEl.value = val;
      } else if (/^#[0-9a-f]{6}$/i.test(val)) {
        const swatchEl = container.querySelector(`[data-pal-key="${palKey}"][data-pal-kind="swatch"]`);
        if (swatchEl) swatchEl.value = val;
      }
      updateAppearanceLive();
    }

    function bindEvents() {
      el.settingsBtn.addEventListener("click", openSettings);
      el.settingsCloseBtn.addEventListener("click", requestCloseSettings);
      el.settingsCancelBtn.addEventListener("click", requestCloseSettings);
      el.settingsKeepEditingBtn.addEventListener("click", () => { el.settingsUnsavedBar.hidden = true; });
      el.settingsDiscardBtn.addEventListener("click", discardAndCloseSettings);
      el.settingsSaveCloseBtn.addEventListener("click", () => saveSettings());
      el.settingsSaveBtn.addEventListener("click", () => saveSettings());

      el.settingsDialog.addEventListener("cancel", e => {
        if (isSettingsDirty()) {
          e.preventDefault();
          el.settingsUnsavedBar.hidden = false;
        } else {
          if (state.config) applyVisualConfig(state.config);
          state.settingsDraft = null;
        }
      });
      el.settingsDialog.addEventListener("click", e => {
        if (e.target === el.settingsDialog) requestCloseSettings();
      });

      el.settingsDialog.querySelector(".settings-tabs").addEventListener("click", e => {
        const btn = e.target.closest("[data-settings-tab]");
        if (btn) setSettingsTab(btn.dataset.settingsTab);
      });

      // Repos & Routing bindings
      el.settingsVisModeGroup.addEventListener("click", e => {
        const btn = e.target.closest("[data-vis-mode]");
        if (!btn || !state.settingsDraft) return;
        const nextMode = btn.dataset.visMode;
        if (nextMode === state.settingsDraft.routing.repo_visibility_mode) return;
        const all = state.allRepos.length ? state.allRepos : state.repos;
        const currentlyVisible = all.filter(isRepoCheckedInDraft).map(r => r.name);
        const currentlyHidden = all.filter(r => !isRepoCheckedInDraft(r)).map(r => r.name);
        state.settingsDraft.routing.repo_visibility_mode = nextMode;
        if (nextMode === "allowlist") {
          state.settingsDraft.routing.include_repos = currentlyVisible;
        } else {
          state.settingsDraft.routing.exclude_repos = currentlyHidden;
        }
        renderSettingsRepoChecklist();
        syncSettingsDirtyUI();
      });

      el.settingsRepoFilter.addEventListener("input", () => {
        state.settingsRepoSearch = el.settingsRepoFilter.value;
        renderSettingsRepoChecklist();
      });

      el.settingsReposSelectAll.addEventListener("click", () => {
        if (!state.settingsDraft) return;
        const all = state.allRepos.length ? state.allRepos : state.repos;
        if (usesAllowlistInDraft(state.settingsDraft.routing)) {
          state.settingsDraft.routing.include_repos = all.map(r => r.name);
        } else {
          state.settingsDraft.routing.exclude_repos = [];
        }
        renderSettingsRepoChecklist();
        syncSettingsDirtyUI();
      });

      el.settingsReposSelectNone.addEventListener("click", () => {
        if (!state.settingsDraft) return;
        const all = state.allRepos.length ? state.allRepos : state.repos;
        if (usesAllowlistInDraft(state.settingsDraft.routing)) {
          state.settingsDraft.routing.include_repos = [];
        } else {
          state.settingsDraft.routing.exclude_repos = all.map(r => r.name);
        }
        renderSettingsRepoChecklist();
        syncSettingsDirtyUI();
      });

      el.settingsRepoChecklist.addEventListener("change", e => {
        const chk = e.target.closest("[data-repo-toggle]");
        if (!chk || !state.settingsDraft) return;
        const repoName = chk.dataset.repoToggle;
        const repoFull = chk.dataset.repoFull || "";
        const match = (val) => val.toLowerCase() === repoName.toLowerCase() || (repoFull && val.toLowerCase() === repoFull.toLowerCase());
        const routing = state.settingsDraft.routing;
        if (usesAllowlistInDraft(routing)) {
          routing.include_repos = routing.include_repos.filter(v => !match(v));
          if (chk.checked) routing.include_repos.push(repoName);
        } else {
          routing.exclude_repos = routing.exclude_repos.filter(v => !match(v));
          if (!chk.checked) routing.exclude_repos.push(repoName);
        }
        renderSettingsRepoChecklist();
        syncSettingsDirtyUI();
      });

      el.cfgGiteaUrl.addEventListener("input", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.routing.gitea_url = el.cfgGiteaUrl.value.trim();
        syncSettingsDirtyUI();
      });
      el.cfgOwner.addEventListener("input", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.routing.owner = el.cfgOwner.value.trim();
        syncSettingsDirtyUI();
      });
      el.cfgRepoDiscovery.addEventListener("change", () => {
        if (!state.settingsDraft) return;
        const all = state.allRepos.length ? state.allRepos : state.repos;
        const currentlyVisible = all.filter(isRepoCheckedInDraft).map(r => r.name);
        state.settingsDraft.routing.repo_discovery = el.cfgRepoDiscovery.value;
        if (state.settingsDraft.routing.repo_discovery === "manual" && state.settingsDraft.routing.include_repos.length === 0) {
          state.settingsDraft.routing.include_repos = currentlyVisible;
        }
        renderSettingsRepoChecklist();
        syncSettingsDirtyUI();
      });
      el.cfgNewIdeaRepo.addEventListener("change", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.routing.new_idea_repo = el.cfgNewIdeaRepo.value;
        syncSettingsDirtyUI();
      });
      el.cfgTypeLabels.addEventListener("change", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.routing.type_labels = parseCsvList(el.cfgTypeLabels.value);
        renderSettingsDynamicDropdowns();
        syncSettingsDirtyUI();
      });
      el.cfgTriageLabels.addEventListener("change", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.routing.triage_labels = parseCsvList(el.cfgTriageLabels.value);
        renderSettingsDynamicDropdowns();
        syncSettingsDirtyUI();
      });

      // Workflow & Queue bindings
      el.cfgDefaultTicketType.addEventListener("change", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.behavior.default_ticket_type = el.cfgDefaultTicketType.value;
        syncSettingsDirtyUI();
      });
      el.cfgDefaultTriageLabel.addEventListener("change", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.behavior.default_triage_label = el.cfgDefaultTriageLabel.value;
        syncSettingsDirtyUI();
      });
      el.cfgComposeFullscreen.addEventListener("change", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.behavior.compose_default_fullscreen = el.cfgComposeFullscreen.checked;
        syncSettingsDirtyUI();
      });
      el.cfgDuplicateWarning.addEventListener("change", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.behavior.enable_duplicate_warning = el.cfgDuplicateWarning.checked;
        syncSettingsDirtyUI();
      });
      el.cfgDefaultSort.addEventListener("change", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.behavior.default_sort = el.cfgDefaultSort.value;
        syncSettingsDirtyUI();
      });
      el.cfgDefaultRepoFilter.addEventListener("change", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.behavior.default_repo_filter = el.cfgDefaultRepoFilter.value;
        syncSettingsDirtyUI();
      });
      el.cfgAutoRefresh.addEventListener("change", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.behavior.auto_refresh_seconds = Number(el.cfgAutoRefresh.value);
        syncSettingsDirtyUI();
      });
      el.cfgMonitorDesktop.addEventListener("change", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.behavior.monitor_default_open.desktop = el.cfgMonitorDesktop.checked;
        syncSettingsDirtyUI();
      });
      el.cfgMonitorMobile.addEventListener("change", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.behavior.monitor_default_open.mobile = el.cfgMonitorMobile.checked;
        syncSettingsDirtyUI();
      });
      el.settingsStaleGrid.addEventListener("input", e => {
        const inp = e.target.closest("[data-stale-stage]");
        if (!inp || !state.settingsDraft) return;
        const stage = inp.dataset.staleStage;
        const raw = inp.value.trim();
        if (!raw) {
          delete state.settingsDraft.behavior.stale_hours[stage];
        } else {
          state.settingsDraft.behavior.stale_hours[stage] = Number(raw);
        }
        syncSettingsDirtyUI();
      });

      // Voice bindings
      el.cfgVoiceProvider.addEventListener("change", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.behavior.voice_provider = el.cfgVoiceProvider.value;
        state.settingsDraft.behavior.enable_voice = el.cfgVoiceProvider.value !== "disabled";
        syncSettingsDirtyUI();
      });
      el.cfgDictationUrl.addEventListener("input", () => {
        if (!state.settingsDraft) return;
        state.dictationUrlDirty = true;
        state.settingsDraft.routing.dictation_core_url = el.cfgDictationUrl.value.trim();
        syncSettingsDirtyUI();
      });
      el.settingsTestDictationBtn.addEventListener("click", () => {
        runDictationProbe(el.settingsDictationProbe, el.cfgDictationUrl.value.trim());
      });

      // Appearance bindings (with live preview)
      el.cfgBrandTitle.addEventListener("input", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.branding.title = el.cfgBrandTitle.value;
        updateAppearanceLive();
      });
      el.cfgBrandSubtitle.addEventListener("input", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.branding.subtitle = el.cfgBrandSubtitle.value;
        updateAppearanceLive();
      });
      el.cfgDefaultTheme.addEventListener("change", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.branding.default_theme = el.cfgDefaultTheme.value;
        syncSettingsDirtyUI();
      });
      el.cfgDensity.addEventListener("change", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.typography.density = el.cfgDensity.value;
        updateAppearanceLive();
      });
      el.cfgFontSans.addEventListener("input", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.typography.font_sans = el.cfgFontSans.value;
        updateAppearanceLive();
      });
      el.cfgFontMono.addEventListener("input", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.typography.font_mono = el.cfgFontMono.value;
        updateAppearanceLive();
      });
      el.cfgFontSize.addEventListener("input", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.typography.base_font_size_px = Number(el.cfgFontSize.value);
        updateAppearanceLive();
      });
      el.cfgRadiusPx.addEventListener("input", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.typography.radius_px = Number(el.cfgRadiusPx.value);
        updateAppearanceLive();
      });

      el.settingsPresetGrid.addEventListener("click", e => {
        const btn = e.target.closest("[data-theme-preset]");
        if (!btn || !state.settingsDraft) return;
        const preset = THEME_PRESETS.find(p => p.id === btn.dataset.themePreset);
        if (!preset) return;
        state.settingsDraft.palettes.light = { ...preset.light };
        state.settingsDraft.palettes.dark = { ...preset.dark };
        renderSettingsAppearancePalettes();
        updateAppearanceLive();
      });

      el.settingsPaletteLight.addEventListener("input", onPaletteInput);
      el.settingsPaletteDark.addEventListener("input", onPaletteInput);

      // Auth, Diagnostics, Export/Import & Reset bindings
      el.cfgAuthProvider.addEventListener("change", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.auth.provider = el.cfgAuthProvider.value;
        syncSettingsDirtyUI();
      });
      el.cfgAuthScopes.addEventListener("change", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.auth.scopes = parseCsvList(el.cfgAuthScopes.value);
        syncSettingsDirtyUI();
      });
      el.cfgAuthTtl.addEventListener("input", () => {
        if (!state.settingsDraft) return;
        state.settingsDraft.auth.session_ttl_hours = Number(el.cfgAuthTtl.value);
        syncSettingsDirtyUI();
      });
      el.settingsTestGiteaBtn.addEventListener("click", runDiagnosticsProbe);
      el.settingsDiagTestDictationBtn.addEventListener("click", () => {
        const urlVal = state.settingsDraft?.routing?.dictation_core_url || state.settingsDiagnostics?.dictation_core_url || "";
        runDictationProbe(el.settingsDiagProbeStatus, urlVal);
      });
      el.settingsExportBtn.addEventListener("click", exportSettingsJson);
      el.settingsImportBtn.addEventListener("click", () => {
        el.settingsImportFile.value = "";
        el.settingsImportFile.click();
      });
      el.settingsImportFile.addEventListener("change", async () => {
        const file = el.settingsImportFile.files?.[0];
        if (!file) return;
        el.settingsError.hidden = true;
        try {
          const text = await file.text();
          const parsed = JSON.parse(text);
          await saveSettings(parsed);
        } catch (err) {
          el.settingsErrorText.textContent = `Import failed: ${err.message || "invalid JSON"}`;
          el.settingsError.hidden = false;
        }
      });
      el.settingsResetBtn.addEventListener("click", () => {
        if (!state.confirmReset) {
          state.confirmReset = true;
          el.settingsResetBtn.textContent = "Confirm reset?";
          el.settingsResetBtn.classList.add("is-confirm");
          return;
        }
        resetSettingsToDefaults();
      });
    }

    return {
      isSettingsDirty,
      openSettings,
      discardAndCloseSettings,
      requestCloseSettings,
      saveSettings,
      resetSettingsToDefaults,
      exportSettingsJson,
      runDictationProbe,
      runDiagnosticsProbe,
      bindEvents
    };
  }

  return {
    PALETTE_TOKENS,
    THEME_PRESETS,
    cloneJson,
    parseCsvList,
    formatApiErrorDetail,
    normalizeDraftFromConfig,
    createController
  };
});
