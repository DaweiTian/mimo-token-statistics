/* MiMo Token Statistics — frontend app */
(() => {
  "use strict";

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

  function systemTheme() {
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }

  const ACCENTS = [
    { id: "lava", name: "熔岩橙", dark: "#ff6a00", light: "#e85d00", metaDark: "#0b1017", metaLight: "#f3f5f8" },
    { id: "gulf", name: "海湾蓝", dark: "#00b4c5", light: "#0e9aa7" },
    { id: "olive", name: "橄榄绿", dark: "#7cb518", light: "#5f8f12" },
    { id: "glow", name: "霞光紫", dark: "#9b7dff", light: "#7c5cfc" },
    { id: "frost", name: "寒霜青", dark: "#2dd4bf", light: "#0d9488" },
    { id: "crimson", name: "璀璨红", dark: "#fb7185", light: "#e11d48" },
    { id: "slate", name: "雅灰", dark: "#8aa4c0", light: "#5b7c99" },
    { id: "night", name: "曜夜蓝", dark: "#5b9dff", light: "#2f6fed" },
  ];

  const CHART_PALETTE = [
    "#5b8def",
    "#3dc9c9",
    "#a78bfa",
    "#4f9e6e",
    "#f0b429",
    "#f87171",
    "#7a8798",
    "#60a5fa",
    "#34d399",
    "#e879f9",
    "#fbbf24",
    "#2dd4bf",
  ];

  function readStoredDays() {
    const raw = sessionStorage.getItem("mimo-ts-days") || "";
    return raw ? raw.split(",").filter(Boolean) : [];
  }

  function readStoredHours() {
    const raw = sessionStorage.getItem("mimo-ts-hours") || "";
    return raw
      ? raw
          .split(",")
          .map((x) => Number(x))
          .filter((x) => Number.isFinite(x))
      : [];
  }

  function readRefreshSec() {
    const n = Number(localStorage.getItem("mimo-ts-refresh") || 15);
    return [5, 10, 15, 30, 60].includes(n) ? n : 15;
  }

  function readShiftMulti() {
    return localStorage.getItem("mimo-ts-shift-multi") !== "0";
  }

  function readFollowSystem() {
    // 默认跟随系统；用户关闭后写 "0"
    return localStorage.getItem("mimo-ts-follow-system") !== "0";
  }

  function normalizeCostPrices(raw) {
    // 单价：元/百万 tokens；按模型 ID 单独定价，未配置的模型走默认单价
    const def = { in: 3, out: 6, cache: 0.025 };
    const num = (v, d) => (Number.isFinite(Number(v)) && Number(v) >= 0 ? Number(v) : d);
    const norm = (p) => ({ in: num(p && p.in, def.in), out: num(p && p.out, def.out), cache: num(p && p.cache, def.cache) });
    const p = raw || {};
    const models = {};
    Object.entries(p.models || {}).forEach(([id, v]) => {
      if (id) models[id] = norm(v);
    });
    return { default: norm(p.default), models };
  }

  function readCostPrices() {
    try {
      const raw = localStorage.getItem("mimo-ts-cost-prices-v2");
      if (raw) return normalizeCostPrices(JSON.parse(raw));
      const old = localStorage.getItem("mimo-ts-cost-prices");
      if (old) return normalizeCostPrices({ default: JSON.parse(old) });
    } catch (_) {}
    return normalizeCostPrices(null);
  }

  function readFilterList(key) {
    try {
      const raw = localStorage.getItem(key);
      const arr = raw ? JSON.parse(raw) : [];
      return Array.isArray(arr) ? arr.filter((x) => typeof x === "string" && x) : [];
    } catch (_) {
      return [];
    }
  }

  function persistDaySelection() {
    if (state.selectedDayDates.length) {
      sessionStorage.setItem("mimo-ts-days", state.selectedDayDates.join(","));
    } else {
      sessionStorage.removeItem("mimo-ts-days");
    }
  }

  function persistHourSelection() {
    if (state.selectedHours.length) {
      sessionStorage.setItem("mimo-ts-hours", state.selectedHours.join(","));
    } else {
      sessionStorage.removeItem("mimo-ts-hours");
    }
  }

  const state = {
    range: localStorage.getItem("mimo-ts-range") || "7",
    data: null,
    sessions: [],
    autoRefresh: true,
    refreshSec: readRefreshSec(),
    shiftMulti: readShiftMulti(),
    followSystem: readFollowSystem(),
    costPrices: readCostPrices(),
    timer: null,
    search: "",
    sort: localStorage.getItem("mimo-ts-sort") || "last",
    modelFilter: "",
    projectFilter: "",
    filterProviders: readFilterList("mimo-ts-filter-providers"),
    filterModels: readFilterList("mimo-ts-filter-models"),
    sessionLimit: Number(localStorage.getItem("mimo-ts-limit") || 5),
    modelLimit: Number(localStorage.getItem("mimo-ts-model-limit") || 5),
    projectLimit: Number(localStorage.getItem("mimo-ts-project-limit") || 5),
    modelSort: localStorage.getItem("mimo-ts-model-sort") || "tokens",
    projectSort: localStorage.getItem("mimo-ts-project-sort") || "tokens",
    theme: readFollowSystem() ? systemTheme() : (localStorage.getItem("mimo-ts-theme") || systemTheme()),
    accent: localStorage.getItem("mimo-ts-accent") || "lava",
    selectedDayDates: readStoredDays(),
    selectedHours: readStoredHours(),
    heatmapWeeks: [],
    hourlyDay: null,
    hourlyReqId: 0,
    hourlySig: "",
    openModel: sessionStorage.getItem("mimo-ts-open-model") || null,
    openProject: sessionStorage.getItem("mimo-ts-open-project") || null,
    openProvider: sessionStorage.getItem("mimo-ts-open-provider") || null,
    // 当前列表展示所用的数据源（区间 or 选中日期）
    rankModels: null,
    rankProjects: null,
    rankProviders: null,
  };

  function persistOpenRanks() {
    if (state.openModel) sessionStorage.setItem("mimo-ts-open-model", state.openModel);
    else sessionStorage.removeItem("mimo-ts-open-model");
    if (state.openProject) sessionStorage.setItem("mimo-ts-open-project", state.openProject);
    else sessionStorage.removeItem("mimo-ts-open-project");
    if (state.openProvider) sessionStorage.setItem("mimo-ts-open-provider", state.openProvider);
    else sessionStorage.removeItem("mimo-ts-open-provider");
  }

  function setOpenModel(name) {
    state.openModel = name;
    persistOpenRanks();
  }

  function setOpenProject(name) {
    state.openProject = name;
    persistOpenRanks();
  }

  function setOpenProvider(name) {
    state.openProvider = name;
    persistOpenRanks();
  }

  function currentRankModels() {
    return state.rankModels || state.data?.by_model || [];
  }

  function currentRankProjects() {
    return state.rankProjects || state.data?.by_project || [];
  }

  function currentRankProviders() {
    return state.rankProviders || state.data?.by_provider || [];
  }

  // softer palette, closer to rank bars / not neon
  const MODEL_COLORS = CHART_PALETTE;

  function animateHourly(fn) {
    const el = $("#hourly-chart");
    if (!el) {
      fn?.();
      return;
    }
    el.classList.add("animate");
    try {
      fn?.();
    } finally {
      setTimeout(() => el.classList.remove("animate"), 620);
    }
  }

  // ── utils ─────────────────────────────────────────────────
  function formatTok(n) {
    n = Number(n) || 0;
    if (!n) return "0";
    if (n >= 1e8) {
      let s = (n / 1e8).toFixed(3).replace(/0+$/, "").replace(/\.$/, "");
      return s + "亿";
    }
    if (n >= 1e4) {
      let s = (n / 1e4).toFixed(2).replace(/0+$/, "").replace(/\.$/, "");
      return s + "万";
    }
    return n.toLocaleString("zh-CN");
  }

  function exact(n) {
    return (Number(n) || 0).toLocaleString("zh-CN");
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function debounce(fn, ms = 200) {
    let t;
    return (...args) => {
      clearTimeout(t);
      t = setTimeout(() => fn(...args), ms);
    };
  }

  function shortPath(p) {
    if (!p) return "";
    const parts = String(p).replace(/[\\/]+$/, "").split(/[\\/]/);
    if (parts.length <= 2) return p;
    return "…/" + parts.slice(-2).join("/");
  }

  function heatLevel(pct) {
    if (!pct || pct <= 0) return 0;
    if (pct <= 15) return 1;
    if (pct <= 35) return 2;
    if (pct <= 65) return 3;
    return 4;
  }

  // ── theme ─────────────────────────────────────────────────
  function accentMeta() {
    const a = ACCENTS.find((x) => x.id === state.accent) || ACCENTS[0];
    return state.theme === "light" ? a.metaLight || "#f3f5f8" : a.metaDark || "#0b1017";
  }

  function applyTheme() {
    document.documentElement.setAttribute("data-theme", state.theme);
    document.documentElement.setAttribute("data-accent", state.accent);
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", accentMeta());
  }

  function setAccent(id) {
    const found = ACCENTS.find((x) => x.id === id);
    if (!found) return;
    state.accent = found.id;
    localStorage.setItem("mimo-ts-accent", found.id);
    applyTheme();
    const name = $("#accent-name");
    if (name) name.textContent = found.name;
    $$("#accent-swatches .accent-swatch").forEach((el) => {
      const on = el.dataset.accent === found.id;
      el.classList.toggle("active", on);
      el.setAttribute("aria-checked", on ? "true" : "false");
    });
    // 首色跟随主题色，重绘饼图
    if (state.data) renderSharePies(state.data);
  }

  function refreshThemeModeSeg() {
    $$("#theme-mode-seg .seg-btn").forEach((btn) => {
      let active = false;
      if (btn.dataset.mode === "system") active = state.followSystem;
      else active = !state.followSystem && state.theme === btn.dataset.mode;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }

  function setThemeMode(mode) {
    if (mode === "system") {
      setFollowSystem(true);
    } else {
      setFollowSystem(false);
      state.theme = mode;
      localStorage.setItem("mimo-ts-theme", mode);
      applyTheme();
    }
    refreshThemeModeSeg();
    syncSettingsControls();
  }

  function toggleTheme() {
    // 跟随系统开启时，手动切换会关闭跟随并记住手动主题
    if (state.followSystem) {
      state.followSystem = false;
      localStorage.setItem("mimo-ts-follow-system", "0");
      syncSettingsControls();
    }
    state.theme = state.theme === "light" ? "dark" : "light";
    localStorage.setItem("mimo-ts-theme", state.theme);
    applyTheme();
    refreshThemeModeSeg();
  }

  // 主题跟随系统变化
  try {
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", (e) => {
      if (!state.followSystem) return;
      state.theme = e.matches ? "dark" : "light";
      applyTheme();
      refreshThemeModeSeg();
    });
  } catch (_) {}

  // 断点切换（手机横竖屏等）后，按实际格宽重排月份标签
  window.addEventListener(
    "resize",
    debounce(() => {
      if (state.heatmapWeeks?.length) layoutHeatmapMonths(state.heatmapWeeks);
    }, 120)
  );

  // ── API ───────────────────────────────────────────────────
  async function fetchJSON(url) {
    const res = await fetch(url, { cache: "no-store", credentials: "same-origin" });
    if (res.status === 401) {
      if (!location.pathname.startsWith("/login")) location.href = "/login";
      throw new Error("需要登录");
    }
    if (!res.ok) {
      let msg = "HTTP " + res.status;
      try {
        const j = await res.json();
        if (j.error) msg = j.error;
      } catch (_) {}
      throw new Error(msg);
    }
    return res.json();
  }

  // 全局过滤查询串（provider / model 多选），附加到所有统计接口
  function filterQuery() {
    const parts = [];
    if (state.filterProviders.length) parts.push(`providers=${encodeURIComponent(state.filterProviders.join(","))}`);
    if (state.filterModels.length) parts.push(`models=${encodeURIComponent(state.filterModels.join(","))}`);
    return parts.length ? "&" + parts.join("&") : "";
  }

  async function loadOverview() {
    const btn = $("#btn-refresh");
    if (btn) btn.disabled = true;
    try {
      const data = await fetchJSON(`/api/overview?range=${encodeURIComponent(state.range)}${filterQuery()}`);
      state.data = data;
      if (data.ok) {
        state.sessions = data.by_session || [];
        renderAll(data);
        hideBanner();
      } else {
        showBanner(data.error || "加载失败", true);
      }
    } catch (err) {
      showBanner("无法连接统计服务：" + err.message + "。请确认 server.py 正在运行。", true);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  // 预取其它时间范围，减少点击后的等待
  async function prefetchRanges() {
    // 先预热最重的 all，再其它轻量范围
    const fq = filterQuery();
    if (state.range !== "all") {
      try {
        await fetch(`/api/overview?range=all${fq}`, { cache: "no-store", credentials: "same-origin" });
      } catch (_) {}
    }
    const light = ["7", "14", "30", "today", "90"].filter((r) => r !== state.range);
    for (const r of light) {
      try {
        await fetch(`/api/overview?range=${r}${fq}`, { cache: "no-store", credentials: "same-origin" });
      } catch (_) {}
    }
  }

  async function loadHealth() {
    try {
      const h = await fetchJSON("/api/health");
      const dbEl = $("#footer-db");
      if (dbEl && h.arch_turns != null) {
        dbEl.textContent = `累计 ${exact(h.arch_turns)} 条请求 · ${exact(h.arch_sessions)} 个会话`;
      }
    } catch (_) {}
  }

  // ── 服务端设置（成本单价持久化） ─────────────────────────
  async function loadServerSettings() {
    try {
      const d = await fetchJSON("/api/settings");
      const s = (d && d.settings) || {};
      if (s.costPrices) {
        state.costPrices = normalizeCostPrices(s.costPrices);
        try {
          localStorage.setItem("mimo-ts-cost-prices-v2", JSON.stringify(state.costPrices));
        } catch (_) {}
      } else if (localStorage.getItem("mimo-ts-cost-prices-v2") || localStorage.getItem("mimo-ts-cost-prices")) {
        // 本地已有旧数据 → 迁移到服务端
        postServerSettings();
      }
      if (state.data) {
        renderKPI(state.data);
        renderModels(currentRankModels());
        renderProjects(currentRankProjects());
        renderProviders(currentRankProviders());
      }
      syncSettingsControls();
    } catch (_) {}
  }

  function postServerSettings() {
    fetch("/api/settings", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ costPrices: state.costPrices }),
    }).catch(() => {});
  }

  // ── 全局过滤（Provider / 模型 多选） ─────────────────────
  function populateFilters(data) {
    const opts = (data && data.filter_options) || {};
    renderFilterList("provider", opts.providers || []);
    renderFilterList("model", opts.models || []);
    updateFilterButtons();
  }

  function renderFilterList(kind, options) {
    const list = $(`#ms-${kind}-list`);
    if (!list) return;
    const selSet = new Set(kind === "provider" ? state.filterProviders : state.filterModels);
    list.innerHTML =
      options
        .map(
          (name) => `
        <label class="ms-item">
          <input type="checkbox" value="${escapeHtml(name)}" ${selSet.has(name) ? "checked" : ""} />
          <span title="${escapeHtml(name)}">${escapeHtml(name)}</span>
        </label>`
        )
        .join("") || `<div class="ms-empty">暂无选项</div>`;
  }

  function updateFilterButtons() {
    [
      ["provider", state.filterProviders],
      ["model", state.filterModels],
    ].forEach(([kind, sel]) => {
      const btn = $(`#ms-${kind}-btn`);
      if (!btn) return;
      btn.classList.toggle("active", sel.length > 0);
      const countEl = btn.querySelector(".ms-count");
      if (countEl) {
        countEl.textContent = sel.length ? `${sel.length} 项` : "";
        countEl.hidden = !sel.length;
      }
    });
    const reset = $("#btn-filter-clear");
    if (reset) reset.hidden = !(state.filterProviders.length || state.filterModels.length);
  }

  function persistFilters() {
    try {
      localStorage.setItem("mimo-ts-filter-providers", JSON.stringify(state.filterProviders));
      localStorage.setItem("mimo-ts-filter-models", JSON.stringify(state.filterModels));
    } catch (_) {}
  }

  const reloadWithFilters = debounce(() => {
    loadOverview().finally(() => {
      if (state.selectedDayDates.length) applyDaySelection();
    });
  }, 250);

  function closeFilterPops() {
    $$(".ms-pop").forEach((p) => (p.hidden = true));
  }

  function bindFilterEvents() {
    $$(".ms").forEach((wrap) => {
      const kind = wrap.id === "ms-provider" ? "provider" : "model";
      const btn = wrap.querySelector(".ms-btn");
      const pop = wrap.querySelector(".ms-pop");
      btn?.addEventListener("click", (e) => {
        e.stopPropagation();
        const willOpen = pop.hidden;
        closeFilterPops();
        pop.hidden = !willOpen;
      });
      pop?.addEventListener("click", (e) => e.stopPropagation());
      pop?.addEventListener("change", (e) => {
        const box = e.target.closest('input[type="checkbox"]');
        if (!box) return;
        const key = kind === "provider" ? "filterProviders" : "filterModels";
        const set = new Set(state[key]);
        if (box.checked) set.add(box.value);
        else set.delete(box.value);
        state[key] = [...set];
        persistFilters();
        updateFilterButtons();
        reloadWithFilters();
      });
      pop?.querySelector("[data-act='all']")?.addEventListener("click", () => {
        const key = kind === "provider" ? "filterProviders" : "filterModels";
        state[key] = [...wrap.querySelectorAll(".ms-item input")].map((x) => x.value);
        wrap.querySelectorAll(".ms-item input").forEach((x) => (x.checked = true));
        persistFilters();
        updateFilterButtons();
        reloadWithFilters();
      });
      pop?.querySelector("[data-act='none']")?.addEventListener("click", () => {
        const key = kind === "provider" ? "filterProviders" : "filterModels";
        state[key] = [];
        wrap.querySelectorAll(".ms-item input").forEach((x) => (x.checked = false));
        persistFilters();
        updateFilterButtons();
        reloadWithFilters();
      });
      const search = pop?.querySelector(".ms-search input");
      search?.addEventListener("input", () => {
        const q = search.value.trim().toLowerCase();
        wrap.querySelectorAll(".ms-item").forEach((row) => {
          row.hidden = q ? !row.textContent.toLowerCase().includes(q) : false;
        });
      });
    });
    document.addEventListener("click", closeFilterPops);
    $("#btn-filter-clear")?.addEventListener("click", () => {
      state.filterProviders = [];
      state.filterModels = [];
      persistFilters();
      $$(".ms-item input").forEach((x) => (x.checked = false));
      updateFilterButtons();
      reloadWithFilters();
    });
    updateFilterButtons();
  }

  function showBanner(msg, isError = false) {
    const el = $("#status-banner");
    if (!el) return;
    el.hidden = false;
    el.classList.toggle("error", isError);
    el.textContent = msg;
  }

  function hideBanner() {
    const el = $("#status-banner");
    if (el) el.hidden = true;
  }

  // ── tooltip / hover card ──────────────────────────────────
  function showTooltip(ev, html) {
    const tip = $("#chart-tooltip");
    if (!tip) return;
    tip.hidden = false;
    tip.innerHTML = html;
    tip.style.transform = "none";

    const rect = tip.getBoundingClientRect();
    const pad = 12;
    const vw = window.innerWidth;
    const vh = window.innerHeight;

    // 默认在指针上方水平居中；靠边时向内收，避免被视口裁切
    let left = ev.clientX - rect.width / 2;
    if (left + rect.width > vw - pad) left = vw - pad - rect.width;
    if (left < pad) left = pad;

    let top = ev.clientY - rect.height - 10;
    if (top < pad) top = Math.min(ev.clientY + 16, vh - rect.height - pad);

    tip.style.left = Math.round(left) + "px";
    tip.style.top = Math.round(Math.max(pad, top)) + "px";
  }

  function hideTooltip() {
    const tip = $("#chart-tooltip");
    if (tip) tip.hidden = true;
  }

  function showHoverCard(ev, html) {
    const card = $("#hover-card");
    if (!card) return;
    card.hidden = false;
    card.innerHTML = html;
    const rect = card.getBoundingClientRect();
    let x = ev.clientX + 14;
    let y = ev.clientY + 10;
    if (x + rect.width > window.innerWidth - 8) x = ev.clientX - rect.width - 10;
    if (y + rect.height > window.innerHeight - 8) y = ev.clientY - rect.height - 10;
    card.style.left = Math.max(8, x) + "px";
    card.style.top = Math.max(8, y) + "px";
  }

  function hideHoverCard() {
    const card = $("#hover-card");
    if (card) card.hidden = true;
  }

  let toastTimer = 0;
  function showToast(msg, ms = 1600) {
    const el = $("#toast");
    if (!el) return;
    el.textContent = msg;
    el.hidden = false;
    requestAnimationFrame(() => el.classList.add("show"));
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      el.classList.remove("show");
      setTimeout(() => {
        el.hidden = true;
      }, 200);
    }, ms);
  }

  // ── render root ───────────────────────────────────────────
  function renderAll(data) {
    populateFilters(data);
    renderKPI(data);
    renderDailyChart(data);
    renderComposition(data);
    renderWeekdayHour(data);
    renderSharePies(data);
    // 已选中日历时，时段活跃 / 排行由选中日期驱动，避免自动刷新时闪回区间汇总
    if (!state.selectedDayDates.length) {
      animateHourly(() => renderHourly(data));
      const hsub0 = $("#hourly-sub");
      if (hsub0) hsub0.textContent = `${data.range_label || ""} · 按小时`;
      renderModels(data.by_model || []);
      renderProjects(data.by_project || []);
      renderProviders(data.by_provider || []);
      populateModelFilter(data);
      state.sessions = data.by_session || [];
      renderSessions();
      const msub0 = $("#models-sub");
      const psub0 = $("#projects-sub");
      const prsub0 = $("#providers-sub");
      const ssub0 = $("#sessions-sub");
      if (msub0) msub0.textContent = data.range_label || "";
      if (psub0) psub0.textContent = data.range_label || "";
      if (prsub0) prsub0.textContent = data.range_label || "";
      if (ssub0) ssub0.textContent = data.range_label || "";
    }
    renderInsights(data);

    const sub = $("#chart-sub");
    if (sub) sub.textContent = `最近 ${data.heat_days || data.chart_days} 天`;

    const ft = $("#footer-time");
    if (ft) {
      ft.textContent = "更新于 " + new Date(data.generated_at).toLocaleTimeString("zh-CN", {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      });
    }
  }

  function trendBadge(pct, label) {
    if (pct == null) return "";
    const up = pct > 0;
    const flat = Math.abs(pct) < 0.05;
    const arrow = flat ? "→" : up ? "↑" : "↓";
    const cls = flat ? "trend-flat" : up ? "trend-up" : "trend-down";
    return `<span class="trend ${cls}" title="${escapeHtml(label || "")}">${arrow} ${Math.abs(pct)}%</span>`;
  }

  function renderKPI(data) {
    const t = data.totals || {};
    const act = data.activity || {};
    const trend = data.trend || null;
    const set = (id, text) => {
      const el = $(id);
      if (el) el.textContent = text;
    };
    // 历史累计：全部有记录的用量，不受顶部区间影响
    const at = data.all_time || {};
    set("#kpi-alltime", at.fmt || formatTok(at.tokens));
    set("#kpi-alltime-meta", `${exact(at.tokens || 0)} tokens · ${at.sessions || 0} 会话 · ${exact(at.turns || 0)} 请求`);

    // 预估总费用：跟随区间（选「全部历史」即全量），按当前配置的模型单价折算
    const costModels = data.by_model || [];
    const rangeCost = anyPricesSet() && costModels.length ? sumCost(costModels.map((m) => calcCost(m, m.model))) : null;
    set("#kpi-cost", rangeCost ? `≈ ${fmtCost(rangeCost.total)} 元` : "—");
    const costMeta = $("#kpi-cost-meta");
    if (costMeta) {
      costMeta.innerHTML = rangeCost
        ? `<span title="按各模型单价折算，未配置的模型用默认单价；缓存写入按输入单价计">${escapeHtml(data.range_label || "")} · 按 ${costModels.length} 个模型折算</span>`
        : "未配置模型单价";
    }

    set("#kpi-today", formatTok(t.today));
    set("#kpi-today-meta", `${exact(t.today)} tokens`);
    set("#kpi-total", t.fmt || formatTok(t.tokens));
    const totalMeta = $("#kpi-total-meta");
    if (totalMeta) {
      totalMeta.innerHTML = `${exact(t.tokens)} tokens · 日均 ${t.avg_daily_fmt}${
        trend ? " " + trendBadge(trend.tokens_delta_pct, trend.label) : ""
      }`;
    }
    set("#kpi-turns", exact(t.turns));
    const turnsMeta = $("#kpi-turns-meta");
    if (turnsMeta) {
      turnsMeta.innerHTML = `${t.sessions || 0} 会话 · 次均 ${t.avg_per_turn_fmt}${
        trend ? " " + trendBadge(trend.turns_delta_pct, trend.label) : ""
      }`;
    }
    set("#kpi-cache", (t.cache_hit ?? 0) + "%");
    set("#kpi-cache-meta", `入 ${formatTok(t.input)} · 出 ${fmtOut(t.output, t.reasoning)} · 缓存 ${formatTok(t.cache)}`);
    set("#kpi-active", `${act.active_days ?? 0} 天`);
    set(
      "#kpi-active-meta",
      `区间 ${act.total_days ?? 0} 天 · 最长连续 ${act.max_streak ?? 0} 天${act.current_streak ? ` · 当前 ${act.current_streak} 天` : ""}`
    );
    set("#kpi-ttft", t.ttft_p50_fmt || "—");
    set(
      "#kpi-ttft-meta",
      t.ttft_samples
        ? `p50 · p90 ${t.ttft_p90_fmt}${t.ttft_text_p50_fmt && t.ttft_text_p50_fmt !== "—" ? ` · 正文 ${t.ttft_text_p50_fmt}` : ""} · 样本 ${exact(t.ttft_samples)}`
        : "暂无分片时间样本"
    );
    set("#kpi-speed", t.speed_p50_fmt || "—");
    set(
      "#kpi-speed-meta",
      t.speed_samples
        ? `p50 · 吞吐 ${t.thru_p50_fmt || "—"} · 样本 ${exact(t.speed_samples)}`
        : "暂无生成速度样本"
    );
    set("#kpi-latency", t.duration_p50_fmt || "—");
    set(
      "#kpi-latency-meta",
      t.duration_samples
        ? `p50 · p90 ${t.duration_p90_fmt} · 最长 ${t.duration_max_fmt}`
        : "暂无完成耗时"
    );
  }

  // ── daily calendar heatmap ────────────────────────────────
  function layoutHeatmapMonths(weeks) {
    const el = $("#heatmap-grid");
    const monthsEl = $("#heatmap-months");
    if (!el || !monthsEl || !weeks?.length) return;
    const cs = getComputedStyle(el);
    const heatGap = parseFloat(cs.columnGap || cs.gap) || 0;
    const heatCellRaw = cs.gridAutoColumns;
    const heatCellW =
      parseFloat(heatCellRaw) ||
      el.querySelector(".hm-cell")?.getBoundingClientRect().width ||
      16;
    const cellPitch = heatCellW + heatGap;
    const monthNames = ["1月", "2月", "3月", "4月", "5月", "6月", "7月", "8月", "9月", "10月", "11月", "12月"];
    let mHtml = "";
    let wi = 0;
    let lastMo = -1;
    weeks.forEach((week) => {
      const first = week.find((d) => d);
      if (first) {
        const mo = Number(first.date.slice(5, 7)) - 1;
        if (mo !== lastMo) {
          lastMo = mo;
          mHtml += `<span style="left:${wi * cellPitch}px">${monthNames[mo]}</span>`;
        }
      }
      wi += 1;
    });
    monthsEl.innerHTML = mHtml;
    monthsEl.style.width = `${Math.max(0, weeks.length * cellPitch - heatGap)}px`;
  }

  function renderDailyChart(data) {
    const el = $("#heatmap-grid");
    const empty = $("#chart-empty");
    if (!el) return;
    const weeks = data.heatmap_weeks || [];
    const hasAny = weeks.some((w) => w.some((d) => d && d.tokens > 0));
    if (!weeks.length || !hasAny) {
      el.innerHTML = "";
      state.heatmapWeeks = [];
      if (empty) empty.hidden = false;
      return;
    }
    if (empty) empty.hidden = true;
    state.heatmapWeeks = weeks;

    const heatDaysFlat = [];
    let html = "";
    let lastMonth = -1;

    weeks.forEach((week) => {
      week.forEach((d) => {
        if (!d) {
          html += `<div class="hm-cell blank" aria-hidden="true"></div>`;
          return;
        }
        heatDaysFlat.push(d);
        const lvl = heatLevel(d.pct);
        const cls = [
          "hm-cell",
          `hm-l${lvl}`,
          d.tokens > 0 ? "has-data" : "",
          d.is_today ? "today" : "",
          state.selectedDayDates.includes(d.date) ? "selected" : "",
        ]
          .filter(Boolean)
          .join(" ");
        const tip = `${d.date} · ${exact(d.tokens)} tokens · ${d.turns} 轮`;
        html += `<button type="button" class="${cls}" data-date="${d.date}" aria-label="${escapeHtml(tip)}"></button>`;
      });
    });
    el.innerHTML = html;
    layoutHeatmapMonths(weeks);

    // 窄屏时默认露出最近日期（今天）
    const scrollBox = el.closest(".heatmap-scroll");
    if (scrollBox) {
      scrollBox.scrollLeft = scrollBox.scrollWidth;
    }

    el.querySelectorAll(".hm-cell").forEach((cell) => {
      if (cell.classList.contains("blank")) return;
      const d = heatDaysFlat.find((x) => x.date === cell.dataset.date);
      const tipHtml = () => {
        if (!d) return "";
        const models = (d.models || []).slice(0, 3);
        return `
          <div class="tt-title">${escapeHtml(d.date)}${d.is_today ? " · 今天" : ""}</div>
          <div class="tt-row"><span>消耗</span><strong>${formatTok(d.tokens)}（${exact(d.tokens)}）</strong></div>
          <div class="tt-row"><span>请求 / 次均</span><strong>${exact(d.turns)} 次/${d.avg_fmt || formatTok(d.turns ? d.tokens / d.turns : 0)}</strong></div>
          <div class="tt-row"><span>入/出/缓存</span><strong>${formatTok(d.input)} / ${formatTok(d.output)} / ${formatTok(d.cache)}</strong></div>
          <div class="tt-row"><span>命中率</span><strong>${d.cache_hit ?? 0}%</strong></div>
          ${models.map((m) => `<div class="tt-row"><span>${escapeHtml(m.model)}</span><strong>${m.share}%</strong></div>`).join("")}`;
      };
      cell.addEventListener("mousemove", (ev) => showTooltip(ev, tipHtml()));
      cell.addEventListener("mouseenter", (ev) => showTooltip(ev, tipHtml()));
      cell.addEventListener("mouseleave", hideTooltip);
      cell.addEventListener("click", (ev) => {
        if (!d) return;
        ev.preventDefault();
        ev.stopPropagation();
        try { window.getSelection()?.removeAllRanges(); } catch (_) {}
        const list = state.selectedDayDates.slice();
        if (ev.shiftKey && state.shiftMulti) {
          const idx = list.indexOf(d.date);
          if (idx >= 0) list.splice(idx, 1);
          else list.push(d.date);
          list.sort();
          state.selectedDayDates = list;
          persistDaySelection();
          el.querySelectorAll(".hm-cell").forEach((c) =>
            c.classList.toggle("selected", state.selectedDayDates.includes(c.dataset.date))
          );
          if (!list.length) closeDayDetail();
          else applyDaySelection();
          return;
        }
        // 普通点击：单选 / 再点取消
        if (list.length === 1 && list[0] === d.date) {
          closeDayDetail();
          return;
        }
        state.selectedDayDates = [d.date];
        persistDaySelection();
        el.querySelectorAll(".hm-cell").forEach((c) =>
          c.classList.toggle("selected", c.dataset.date === d.date)
        );
        applyDaySelection();
      });
    });

    if (state.selectedDayDates.length) {
      applyDaySelection();
    }
  }

  function selectedDayObjects(heatDaysFlat) {
    return state.selectedDayDates
      .map((date) => heatDaysFlat.find((d) => d.date === date))
      .filter(Boolean);
  }

  function modelDetailHoverHtml(d) {
    const tokens = Number(d.tokens) || 0;
    const share = Number(d.share) || 0;
    const turns = Number(d.turns) || 0;
    return `
      <div class="hc-title">${escapeHtml(d.model || "")}</div>
      <div class="hc-row"><span>消耗</span><strong>${formatTok(tokens)}（${exact(tokens)}）</strong></div>
      <div class="hc-row"><span>占比</span><strong>${share}%</strong></div>
      ${turns ? `<div class="hc-row"><span>请求 / 次均</span><strong>${exact(turns)} 次/${formatTok(tokens / turns)}</strong></div>` : ""}
      <div class="hc-row"><span>入/出/缓存</span><strong>${formatTok(Number(d.input) || 0)} / ${formatTok(Number(d.output) || 0)} / ${formatTok(Number(d.cache) || 0)}</strong></div>
      <div class="hc-row"><span>命中率</span><strong>${Number(d.cache_hit) || 0}%</strong></div>`;
  }

  function bindDayDetailHover(root) {
    root.querySelectorAll("[data-model]").forEach((row) => {
      const payload = {
        model: row.dataset.model,
        tokens: row.dataset.tokens,
        share: row.dataset.share,
        turns: row.dataset.turns,
        input: row.dataset.input,
        output: row.dataset.output,
        cache: row.dataset.cache,
        cache_hit: row.dataset.cacheHit,
      };
      const html = modelDetailHoverHtml(payload);
      row.addEventListener("mousemove", (ev) => showHoverCard(ev, html));
      row.addEventListener("mouseenter", (ev) => showHoverCard(ev, html));
      row.addEventListener("mouseleave", hideHoverCard);
    });
  }

  function renderDayDetailPanel(payload, title) {
    const box = $("#day-detail");
    if (!box) return;
    openDetailPanel(box);
    const dateEl = $("#day-detail-date");
    const statsEl = $("#day-detail-stats");
    if (dateEl) dateEl.textContent = title;
    if (statsEl) {
      const avg = payload.avg_fmt || formatTok(payload.turns ? payload.tokens / payload.turns : 0);
      statsEl.innerHTML = `
        <div class="ss-row">
          <div class="ss-item"><span class="ss-l">消耗</span><span class="ss-v">${escapeHtml(payload.fmt || formatTok(payload.tokens))}</span><span class="ss-x">${exact(payload.tokens)}</span></div>
          <div class="ss-item"><span class="ss-l">请求</span><span class="ss-v">${exact(payload.turns)}</span></div>
          <div class="ss-item"><span class="ss-l">次均</span><span class="ss-v">${escapeHtml(avg)}</span></div>
          <div class="ss-item"><span class="ss-l">命中率</span><span class="ss-v">${payload.cache_hit ?? 0}%</span></div>
          ${payload.ttft_p50_fmt ? `<div class="ss-item" title="发起本轮调用到模型首 token（含思考）；正文 = 到首个正文分片"><span class="ss-l">首token</span><span class="ss-v">${escapeHtml(payload.ttft_p50_fmt)}${payload.ttft_text_p50_fmt && payload.ttft_text_p50_fmt !== "—" ? ` · 正文 ${escapeHtml(payload.ttft_text_p50_fmt)}` : ""}</span></div>` : ""}
          ${payload.speed_p50_fmt ? `<div class="ss-item"><span class="ss-l">生成速度</span><span class="ss-v">${escapeHtml(payload.speed_p50_fmt)}</span></div>` : ""}
        </div>
        <div class="ss-io"><span>入 ${formatTok(payload.input)}</span><span>出 ${formatTok(payload.output)}</span><span>缓存 ${formatTok(payload.cache)}</span></div>`;
    }
    const modelsEl = $("#day-detail-models");
    if (!modelsEl) return;
    const models = payload.models || [];
    if (!models.length) {
      modelsEl.innerHTML = `<div style="color:var(--text-3);font-size:12px">无消耗</div>`;
      return;
    }
    modelsEl.innerHTML = models
      .map((m, i) =>
        rankRow({
          name: m.model,
          meta: `${formatTok(m.tokens)} · ${m.share}%`,
          pct: m.share,
          fillClass: `model-${i % 4}`,
          dataAttrs: `data-model="${escapeHtml(m.model)}" data-tokens="${m.tokens}" data-share="${m.share}" data-turns="${m.turns || 0}" data-input="${m.input || 0}" data-output="${m.output || 0}" data-cache="${m.cache || 0}" data-cache-hit="${m.cache_hit || 0}"`,
        })
      )
      .join("");
    bindDayDetailHover(modelsEl);
  }

  function applyDaySelection() {
    const dates = state.selectedDayDates.slice();
    if (!dates.length) {
      closeDayDetail();
      return;
    }
    syncDaysDetail(dates);
  }

  function selectionLabel(dates) {
    if (dates.length === 1) return dates[0];
    if (dates.length <= 3) return dates.join(", ");
    return `${dates[0]} … ${dates[dates.length - 1]} · ${dates.length} 天`;
  }

  function restoreRangeRanks() {
    const data = state.data;
    if (!data) return;
    renderModels(data.by_model || []);
    renderProjects(data.by_project || []);
    renderProviders(data.by_provider || []);
    renderSharePies(data);
    populateModelFilter(data);
    state.sessions = data.by_session || [];
    renderSessions();
    const msub = $("#models-sub");
    const psub = $("#projects-sub");
    const prsub = $("#providers-sub");
    const ssub = $("#sessions-sub");
    if (msub) msub.textContent = data.range_label || "";
    if (psub) psub.textContent = data.range_label || "";
    if (prsub) prsub.textContent = data.range_label || "";
    if (ssub) ssub.textContent = data.range_label || "";
  }

  function applySelectedDayRanks(d) {
    const label = selectionLabel(state.selectedDayDates);
    renderModels(d.by_model || []);
    renderProjects(d.by_project || []);
    renderProviders(d.by_provider || []);
    renderSharePies({
      by_model: d.by_model || [],
      by_provider: d.by_provider || [],
      range_label: label,
      totals: { tokens: (d.by_model || []).reduce((a, x) => a + (x.tokens || 0), 0) },
    });
    populateModelFilter({ by_model: d.by_model || [], by_project: d.by_project || [] });
    state.sessions = d.by_session || [];
    renderSessions();
    const msub = $("#models-sub");
    const psub = $("#projects-sub");
    const prsub = $("#providers-sub");
    const ssub = $("#sessions-sub");
    if (msub) msub.textContent = label;
    if (psub) psub.textContent = label;
    if (prsub) prsub.textContent = label;
    if (ssub) ssub.textContent = label;
  }

  async function syncDaysDetail(dates) {
    const box = $("#day-detail");
    openDetailPanel(box);
    const dateEl = $("#day-detail-date");
    const statsEl = $("#day-detail-stats");
    const modelsEl = $("#day-detail-models");
    const label = selectionLabel(dates);
    if (dateEl) dateEl.textContent = dates.length === 1 ? dates[0] : `${dates.join(", ")} · ${dates.length} 天`;
    if (statsEl) statsEl.innerHTML = `<div style="color:var(--text-3);font-size:12px">汇总中…</div>`;
    if (modelsEl) modelsEl.innerHTML = "";
    const reqId = ++state.hourlyReqId;
    try {
      const d = await fetchJSON(`/api/days-hourly?dates=${encodeURIComponent(dates.join(","))}${filterQuery()}`);
      if (reqId !== state.hourlyReqId || JSON.stringify(state.selectedDayDates) !== JSON.stringify(dates)) return;
      if (!d.ok) return;
      renderDayDetailPanel(
        {
          tokens: d.tokens || d.total,
          fmt: d.total_fmt,
          turns: d.turns,
          avg_fmt: d.avg_fmt,
          cache_hit: d.cache_hit,
          ttft_p50_fmt: d.ttft_p50_fmt,
          ttft_text_p50_fmt: d.ttft_text_p50_fmt,
          speed_p50_fmt: d.speed_p50_fmt,
          input: d.input,
          output: d.output,
          cache: d.cache,
          models: d.models,
        },
        dates.length === 1 ? dates[0] : `${dates.join(", ")} · ${dates.length} 天`
      );
      const hsub = $("#hourly-sub");
      if (hsub) hsub.textContent = `${label} · 按小时`;
      animateHourly(() =>
        renderHourly({
          hourly: d.hourly || [],
          hourly_models: d.hourly_models || [],
          insights: {
            peak_hour:
              d.peak_hour != null
                ? { hour: d.peak_hour, fmt: formatTokenFromHour(d.hourly, d.peak_hour) }
                : null,
          },
        })
      );
      // 模型 / 项目 / 会话跟随选中日期
      applySelectedDayRanks(d);
    } catch (_) {}
  }

  function openDetailPanel(box) {
    if (!box) return;
    box.hidden = false;
    box.classList.add("open");
  }

  function closeDetailPanel(box) {
    if (!box) return;
    box.classList.remove("open");
    box.hidden = true;
  }

  function closeDayDetail() {
    state.selectedDayDates = [];
    persistDaySelection();
    const box = $("#day-detail");
    closeDetailPanel(box);
    $$(".hm-cell.selected").forEach((c) => c.classList.remove("selected"));
    restoreRangeRanks();
    syncHourlyForDays(null);
  }

  async function syncHourlyForDays(dates) {
    const base = state.data;
    const hsub = $("#hourly-sub");
    const reqId = ++state.hourlyReqId;
    const el = $("#hourly-chart");
    if (el) el.classList.add("animate");
    const key = dates && dates.length ? dates.join(",") : "";
    state.hourlyDay = key || null;

    if (!key) {
      if (base) {
        animateHourly(() => renderHourly(base));
        if (hsub) hsub.textContent = `${base.range_label || ""} · 按小时`;
      }
      return;
    }
    if (hsub) {
      hsub.textContent =
        dates.length === 1 ? `${dates[0]} · 按小时` : `${dates.join(", ")} · 按小时`;
    }
    try {
      const url =
        dates.length === 1
          ? `/api/day-hourly?date=${encodeURIComponent(dates[0])}${filterQuery()}`
          : `/api/days-hourly?dates=${encodeURIComponent(dates.join(","))}${filterQuery()}`;
      const d = await fetchJSON(url);
      if (reqId !== state.hourlyReqId || (state.selectedDayDates.join(",") || "") !== key) return;
      if (!d.ok) {
        if (base) renderHourly(base);
        return;
      }
      animateHourly(() =>
        renderHourly({
          hourly: d.hourly || [],
          hourly_models: d.hourly_models || [],
          insights: {
            peak_hour:
              d.peak_hour != null
                ? {
                    hour: d.peak_hour,
                    fmt: formatTokenFromHour(d.hourly, d.peak_hour),
                  }
                : null,
          },
        })
      );
    } catch (_) {
      if (reqId === state.hourlyReqId && base) renderHourly(base);
    } finally {
      setTimeout(() => el?.classList.remove("animate"), 620);
    }
  }

  function formatTokenFromHour(hours, hour) {
    const h = (hours || []).find((x) => x.hour === hour);
    return h?.fmt || "0";
  }

  // ── hourly stacked bars by model ──────────────────────────
  let hourlyCache = { hours: [], models: [], peakHour: null };

  function buildHourlyShell(el, hours, modelNames, peakHour) {
    el.innerHTML = hours
      .map((h) => {
        const selected = state.selectedHours.includes(h.hour) ? " selected" : "";
        const peak = h.hour === peakHour ? " peak" : "";
        return `
          <div class="hour-col${peak}${selected}" tabindex="0" data-hour="${h.hour}" style="--i:${h.hour}">
            <div class="hour-bar-area">
              <div class="hour-bars" style="height:0%"></div>
            </div>
            <div class="hour-label">${h.hour}</div>
          </div>`;
      })
      .join("");

    const tipHtml = (h) => {
      const item = hourlyCache.hours.find((x) => x.hour === h);
      if (!item) return "";
      const stacks = (item.stacks || []).filter((s) => s.tokens > 0).slice(0, 5);
      const sum = stacks.reduce((a, s) => a + s.tokens, 0) || 1;
      const tin = stacks.reduce((a, s) => a + (s.input || 0), 0);
      const tout = stacks.reduce((a, s) => a + (s.output || 0), 0);
      const tcache = stacks.reduce((a, s) => a + (s.cache || 0), 0);
      return `
        <div class="tt-title">${String(h).padStart(2, "0")}:00</div>
        <div class="tt-row"><span>消耗</span><strong>${formatTok(item.tokens)}（${exact(item.tokens)}）</strong></div>
        <div class="tt-row"><span>请求 / 次均</span><strong>${exact(item.turns)} 次/${item.avg_fmt || formatTok(item.turns ? item.tokens / item.turns : 0)}</strong></div>
        <div class="tt-row"><span>入/出/缓存</span><strong>${formatTok(tin)} / ${formatTok(tout)} / ${formatTok(tcache)}</strong></div>
        <div class="tt-row"><span>命中率</span><strong>${item.cache_hit ?? 0}%</strong></div>
        ${stacks
          .map(
            (s) =>
              `<div class="tt-row"><span>${escapeHtml(s.model)}</span><strong>${round1((s.tokens / sum) * 100)}%</strong></div>`
          )
          .join("")}`;
    };

    el.querySelectorAll(".hour-col").forEach((col) => {
      const h = Number(col.dataset.hour);
      const show = (ev) => showTooltip(ev, tipHtml(h));
      col.addEventListener("mousemove", show);
      col.addEventListener("mouseenter", show);
      col.addEventListener("mouseleave", hideTooltip);
      const toggleHour = (ev) => {
        if (ev) {
          ev.preventDefault?.();
          try { window.getSelection()?.removeAllRanges(); } catch (_) {}
        }
        const list = state.selectedHours.slice();
        if (ev && ev.shiftKey && state.shiftMulti) {
          const idx = list.indexOf(h);
          if (idx >= 0) list.splice(idx, 1);
          else list.push(h);
          list.sort((a, b) => a - b);
          state.selectedHours = list;
          persistHourSelection();
          el.querySelectorAll(".hour-col").forEach((c) =>
            c.classList.toggle("selected", state.selectedHours.includes(Number(c.dataset.hour)))
          );
          if (!list.length) closeHourDetail();
          else applyHourSelection();
          return;
        }
        if (list.length === 1 && list[0] === h) {
          closeHourDetail();
          return;
        }
        state.selectedHours = [h];
        persistHourSelection();
        el.querySelectorAll(".hour-col").forEach((c) =>
          c.classList.toggle("selected", Number(c.dataset.hour) === h)
        );
        const item = hourlyCache.hours.find((x) => x.hour === h);
        showHourDetail(item, h);
      };
      col.addEventListener("click", (ev) => toggleHour(ev));
      col.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          toggleHour(e);
        }
      });
    });
  }

  function applyHourSelection() {
    const list = state.selectedHours;
    if (!list.length) {
      closeHourDetail();
      return;
    }
    if (list.length === 1) {
      const item = hourlyCache.hours.find((x) => x.hour === list[0]);
      showHourDetail(item, list[0]);
      return;
    }
    // 多选：合并所选小时
    const picked = list
      .map((h) => hourlyCache.hours.find((x) => x.hour === h))
      .filter(Boolean);
    if (!picked.length) {
      closeHourDetail();
      return;
    }
    const tokens = picked.reduce((a, x) => a + x.tokens, 0);
    const turns = picked.reduce((a, x) => a + x.turns, 0);
    const input = picked.reduce((a, x) => a + (x.input || 0), 0);
    const output = picked.reduce((a, x) => a + (x.output || 0), 0);
    const cache = picked.reduce((a, x) => a + (x.cache || 0), 0);
    const cr = picked.reduce((a, x) => a + (x.cache_read || 0), 0);
    const cw = picked.reduce((a, x) => a + (x.cache_write || 0), 0);
    const modelMap = new Map();
    picked.forEach((x) => {
      (x.stacks || []).forEach((s) => {
        if (!s.tokens) return;
        const cur = modelMap.get(s.model) || {
          model: s.model,
          tokens: 0,
          turns: 0,
          input: 0,
          output: 0,
          cache: 0,
          cache_read: 0,
          cache_write: 0,
        };
        cur.tokens += s.tokens;
        cur.turns += s.turns || 0;
        cur.input += s.input || 0;
        cur.output += s.output || 0;
        cur.cache += s.cache || 0;
        cur.cache_read += s.cache_read || 0;
        cur.cache_write += s.cache_write || 0;
        modelMap.set(s.model, cur);
      });
    });
    const models = [...modelMap.values()]
      .sort((a, b) => b.tokens - a.tokens)
      .map((m) => ({
        ...m,
        share: tokens ? round1((m.tokens / tokens) * 100) : 0,
        cache_hit: m.cache_read + m.cache_write + m.input > 0
          ? Math.round((m.cache_read / (m.cache_read + m.cache_write + m.input)) * 100)
          : 0,
      }));
    showHourDetail(
      {
        tokens,
        turns,
        input,
        output,
        cache,
        cache_hit: cr + cw + input > 0 ? Math.round((cr / (cr + cw + input)) * 100) : 0,
        avg_fmt: formatTok(turns ? tokens / turns : 0),
        stacks: models,
      },
      list[0],
      list[list.length - 1],
      list.length
    );
  }

  function paintHourlyBars(el, hours, peakHour) {
    const max = Math.max(...hours.map((h) => h.tokens), 0);
    el.querySelectorAll(".hour-col").forEach((col) => {
      const h = Number(col.dataset.hour);
      const item = hours.find((x) => x.hour === h);
      if (!item) return;
      const bars = col.querySelector(".hour-bars");
      if (!bars) return;
      const hPct = max ? Math.max(item.tokens > 0 ? 3 : 0, (item.tokens / max) * 100) : 0;
      const stacks = (item.stacks || []).filter((s) => s.tokens > 0);
      const totalStack = stacks.reduce((a, s) => a + (s.tokens || 0), 0) || 1;
      const need = Math.max(stacks.length, bars.children.length);

      // 固定段槽位，高度用 0 过渡，避免 innerHTML 重建闪烁
      while (bars.children.length < need) {
        const div = document.createElement("div");
        div.className = "hour-seg";
        div.style.height = "0%";
        bars.appendChild(div);
      }
      for (let i = 0; i < bars.children.length; i++) {
        const node = bars.children[i];
        const s = stacks[i];
        const color = MODEL_COLORS[i % MODEL_COLORS.length];
        node.style.background = color;
        node.style.height = s ? `${((s.tokens || 0) / totalStack) * 100}%` : "0%";
      }
      bars.style.height = `${hPct}%`;
      col.classList.toggle("peak", item.hour === peakHour);
      col.classList.toggle("selected", state.selectedHours.includes(h));
    });
  }

  function renderHourly(data) {
    const el = $("#hourly-chart");
    if (!el) return;
    const hours = data.hourly || [];
    const modelNames = data.hourly_models || [];
    const peakHour = data.insights?.peak_hour?.hour ?? null;
    hourlyCache = { hours, models: modelNames, peakHour };

    const legend = $("#hour-legend");
    if (legend) {
      const sig = modelNames.join("|");
      if (legend.dataset.sig !== sig) {
        legend.innerHTML = modelNames
          .map((name, i) => {
            const color = MODEL_COLORS[i % MODEL_COLORS.length];
            return `<span class="leg"><i class="sw" style="background:${color}"></i>${escapeHtml(name)}</span>`;
          })
          .join("");
        legend.dataset.sig = sig;
      }
    }

    // 只在首次建 24 列骨架；之后永不重建，避免切范围/日期时整表闪烁
    if (el.children.length !== hours.length) {
      buildHourlyShell(el, hours, modelNames, peakHour);
      state.hourlySig = `shell:${hours.length}`;
    }
    paintHourlyBars(el, hours, peakHour);

    if (state.selectedHours.length) {
      applyHourSelection();
    } else {
      const box = $("#hour-detail");
      if (box && !box.hidden) closeHourDetail();
    }

    const chip = $("#peak-hour-chip");
    if (chip) {
      chip.textContent =
        peakHour != null
          ? `高峰 ${String(peakHour).padStart(2, "0")}:00 · ${formatTokenFromHour(hours, peakHour)}`
          : "暂无高峰";
    }
  }

  function showHourDetail(h, hour, hourEnd = null, count = 1) {
    const box = $("#hour-detail");
    if (!box || !h) return;
    openDetailPanel(box);
    const dateEl = $("#hour-detail-date");
    const statsEl = $("#hour-detail-stats");
    if (dateEl) {
      if (hourEnd != null && count > 1) {
        const hours = state.selectedHours.map((x) => String(x).padStart(2, "0"));
        dateEl.textContent = `${hours.join(", ")} 点 · ${count} 个时段`;
      } else {
        dateEl.textContent = `${String(hour).padStart(2, "0")}:00–${String(hour).padStart(2, "0")}:59`;
      }
    }
    if (statsEl) {
      const avg = h.avg_fmt || formatTok(h.turns ? h.tokens / h.turns : 0);
      statsEl.innerHTML = `
        <div class="ss-row">
          <div class="ss-item"><span class="ss-l">消耗</span><span class="ss-v">${formatTok(h.tokens)}</span><span class="ss-x">${exact(h.tokens)}</span></div>
          <div class="ss-item"><span class="ss-l">请求</span><span class="ss-v">${exact(h.turns)}</span></div>
          <div class="ss-item"><span class="ss-l">次均</span><span class="ss-v">${escapeHtml(avg)}</span></div>
          <div class="ss-item"><span class="ss-l">命中率</span><span class="ss-v">${h.cache_hit ?? 0}%</span></div>
        </div>
        <div class="ss-io"><span>入 ${formatTok(h.input || 0)}</span><span>出 ${formatTok(h.output || 0)}</span><span>缓存 ${formatTok(h.cache || 0)}</span></div>`;
    }
    const modelsEl = $("#hour-detail-models");
    if (!modelsEl) return;
    const stacks = (h.stacks || []).filter((s) => s.tokens > 0);
    if (!stacks.length) {
      modelsEl.innerHTML = `<div style="color:var(--text-3);font-size:12px">该时段无消耗</div>`;
      return;
    }
    const max = stacks[0].tokens || 1;
    const sum = stacks.reduce((a, s) => a + s.tokens, 0) || 1;
    modelsEl.innerHTML = stacks
      .map((s, i) => {
        const share = round1((s.tokens / sum) * 100);
        return rankRow({
          name: s.model,
          meta: `${formatTok(s.tokens)} · ${share}%`,
          pct: share,
          fillClass: `model-${i % 4}`,
          dataAttrs: `data-model="${escapeHtml(s.model)}" data-tokens="${s.tokens}" data-share="${share}" data-turns="${s.turns || 0}" data-input="${s.input || 0}" data-output="${s.output || 0}" data-cache="${s.cache || 0}" data-cache-hit="${s.cache_hit || 0}"`,
        });
      })
      .join("");
    bindDayDetailHover(modelsEl);
  }

  function closeHourDetail() {
    state.selectedHours = [];
    persistHourSelection();
    const box = $("#hour-detail");
    closeDetailPanel(box);
    $$(".hour-col.selected").forEach((c) => c.classList.remove("selected"));
  }

  function round1(n) {
    return Math.round(n * 10) / 10;
  }

  // ── rank rows ─────────────────────────────────────────────
  function rankRow({ name, meta, pct, sub, fillClass = "", id = "", kind = "", open = false, detail = "", dataAttrs = "" }) {
    // meta: "6.91亿 · 72.1%" → 消耗加粗、占比弱化
    let metaHtml = escapeHtml(meta || "");
    const m = (meta || "").match(/^(.*?)( · )([\d.]+%)(.*)$/);
    if (m) {
      metaHtml = `<strong>${escapeHtml(m[1])}</strong>${m[2]}${escapeHtml(m[3])}${escapeHtml(m[4] || "")}`;
    }
    return `
      <div class="rank-row${open ? " open" : ""}" data-id="${escapeHtml(id)}" data-kind="${kind}" data-name="${escapeHtml(name)}" ${dataAttrs} tabindex="0" role="button">
        <div class="rank-top">
          <div class="rank-name" title="${escapeHtml(name)}">${escapeHtml(name)}</div>
          <div class="rank-meta">${metaHtml}</div>
        </div>
        <div class="rank-bar"><div class="rank-fill ${fillClass}" style="width:${Math.max(1, Math.min(100, pct || 0))}%"></div></div>
        ${sub ? `<div class="rank-sub" title="${escapeHtml(sub)}">${escapeHtml(sub)}</div>` : ""}
        ${detail}
      </div>`;
  }

  function formatShare(p) {
    const n = Number(p) || 0;
    return n >= 10 ? `${n.toFixed(1).replace(/\.0$/, "")}%` : `${n.toFixed(1)}%`;
  }

  function fmtSpeed(v) {
    const n = Number(v) || 0;
    if (n <= 0) return "—";
    return `${n.toFixed(1).replace(/\.0$/, "")} tok/s`;
  }

  // 「出」对齐官方控制台口径：output + reasoning（推理 token 计入输出）
  function fmtOut(output, reasoning) {
    return formatTok((Number(output) || 0) + (Number(reasoning) || 0));
  }

  // 费用估算：单价为元/百万 tokens，按模型 ID 取价；缓存写入按输入单价计
  function priceFor(modelId) {
    const cp = state.costPrices || {};
    return (cp.models && cp.models[modelId]) || cp.default || { in: 3, out: 6, cache: 0.025 };
  }

  function costFromBuckets(input, outGen, cacheRead, cacheWrite, modelId) {
    const p = priceFor(modelId);
    const pin = Number(p.in) || 0;
    const pout = Number(p.out) || 0;
    const pcache = Number(p.cache) || 0;
    const cIn = ((Number(input) || 0) / 1e6) * pin;
    const cOut = ((Number(outGen) || 0) / 1e6) * pout;
    const cCache = ((Number(cacheRead) || 0) / 1e6) * pcache;
    const cCw = ((Number(cacheWrite) || 0) / 1e6) * pin;
    return { total: cIn + cOut + cCache + cCw, in: cIn, out: cOut, cache: cCache };
  }

  // by_model / totals 口径：output 不含 reasoning
  function calcCost(d, modelId) {
    return costFromBuckets(d.input, (Number(d.output) || 0) + (Number(d.reasoning) || 0), d.cache_read, d.cache_write, modelId);
  }

  // pack_mstat 口径：output 已含 reasoning
  function calcCostPacked(m) {
    return costFromBuckets(m.input, m.output, m.cache_read, m.cache_write, m.model);
  }

  function anyPricesSet() {
    const cp = state.costPrices || {};
    const all = [cp.default].concat(Object.values(cp.models || {}));
    return all.some((p) => p && ((Number(p.in) || 0) > 0 || (Number(p.out) || 0) > 0 || (Number(p.cache) || 0) > 0));
  }

  function sumCost(list) {
    const s = { total: 0, in: 0, out: 0, cache: 0 };
    list.forEach((c) => {
      s.total += c.total;
      s.in += c.in;
      s.out += c.out;
      s.cache += c.cache;
    });
    return s;
  }

  function fmtCost(v) {
    const n = Number(v) || 0;
    return n >= 1 ? n.toFixed(2) : n.toFixed(3);
  }

  function priceSource(modelId) {
    return (state.costPrices.models || {})[modelId] ? modelId : "默认单价";
  }

  function costRowHtml(d) {
    if (!anyPricesSet()) return "";
    const c = calcCost(d, d.model);
    const p = priceFor(d.model);
    const tip = `输入 ${c.in.toFixed(2)} + 输出 ${c.out.toFixed(2)} + 缓存命中 ${c.cache.toFixed(2)} 元（${priceSource(d.model)}：${p.in}/${p.out}/${p.cache} 元/百万 tokens；缓存写入按输入价）`;
    return `<div class="mini-row"><span class="n">费用估算</span><span class="v" title="${escapeHtml(tip)}">≈ ${fmtCost(c.total)} 元</span></div>`;
  }

  function providerCostRowHtml(p) {
    if (!anyPricesSet()) return "";
    const parts = (p.models || []).map((m) => ({ model: m.model, c: calcCostPacked(m) }));
    if (!parts.length) return "";
    const total = sumCost(parts.map((x) => x.c));
    let tip;
    if (parts.length === 1) {
      const x = parts[0];
      const pr = priceFor(x.model);
      tip = `输入 ${x.c.in.toFixed(2)} + 输出 ${x.c.out.toFixed(2)} + 缓存命中 ${x.c.cache.toFixed(2)} 元（${priceSource(x.model)}：${pr.in}/${pr.out}/${pr.cache} 元/百万 tokens）`;
    } else {
      tip = parts.map((x) => `${x.model} ${fmtCost(x.c.total)} 元`).join(" · ") + "（按各模型单价折算）";
    }
    return `<div class="mini-row"><span class="n">费用估算</span><span class="v" title="${escapeHtml(tip)}">≈ ${fmtCost(total.total)} 元</span></div>`;
  }

  function sortRankItems(list, mode, tokensKey = "tokens") {
    const arr = list.slice();
    const num = (x, k) => Number(x?.[k]) || 0;
    switch (mode) {
      case "last":
        arr.sort((a, b) => num(b, "last") - num(a, "last"));
        break;
      case "turns":
        arr.sort((a, b) => num(b, "turns") - num(a, "turns"));
        break;
      case "avg":
        arr.sort((a, b) => num(b, "avg") - num(a, "avg"));
        break;
      case "input":
        arr.sort((a, b) => num(b, "input") - num(a, "input"));
        break;
      case "output":
        arr.sort((a, b) => num(b, "output") - num(a, "output"));
        break;
      case "cache":
        arr.sort((a, b) => num(b, "cache") - num(a, "cache"));
        break;
      case "hit":
        arr.sort((a, b) => num(b, "cache_hit") - num(a, "cache_hit"));
        break;
      default:
        arr.sort((a, b) => num(b, tokensKey) - num(a, tokensKey));
    }
    return arr;
  }

  function renderModels(models) {
    const el = $("#model-list");
    if (!el) return;
    state.rankModels = models;
    if (!models.length) {
      el.innerHTML = `<div style="color:var(--text-3);font-size:12px;padding:16px 0">暂无数据</div>`;
      return;
    }
    const sorted = sortRankItems(models, state.modelSort);
    const limit = state.modelLimit > 0 ? state.modelLimit : sorted.length;
    el.innerHTML = sorted
      .slice(0, limit)
      .map((m, i) => {
        const open = state.openModel === m.model;
        return rankRow({
          name: m.model,
          meta: `${m.fmt} · ${formatShare(m.share)} · 命中 ${m.cache_hit}%`,
          pct: m.share,
          sub: `${m.turns} 次/${m.avg_fmt}`,
          fillClass: `model-${i % 4}`,
          id: m.model,
          kind: "model",
          open,
          detail: open ? renderModelDetail(m) : "",
        });
      })
      .join("");

    bindRankEvents(el, "model", models);
  }

  function renderModelDetail(m) {
    const sessions = m.top_sessions || [];
    const turns = m.turns || 0;
    return `
      <div class="rank-detail">
        <div class="rank-detail-head">
          <span class="rank-detail-title">指标</span>
          <button type="button" class="rank-detail-close" data-collapse="1" aria-label="收起">×</button>
        </div>
        <div class="rank-detail-grid">
          <div class="mini-row"><span class="n">请求 / 次均</span><span class="v">${exact(turns)} 次/${m.avg_fmt || formatTok(turns ? m.tokens / turns : 0)}</span></div>
          <div class="mini-row"><span class="n">入/出/缓存</span><span class="v" title="出 = 输出 ${formatTok(m.output)} + 推理 ${formatTok(m.reasoning)}（对齐官方口径）">${formatTok(m.input)} / ${fmtOut(m.output, m.reasoning)} / ${formatTok(m.cache)}</span></div>
          <div class="mini-row"><span class="n">会话</span><span class="v">${m.sessions || 0}</span></div>
          <div class="mini-row"><span class="n">命中率</span><span class="v">${m.cache_hit}%</span></div>
          <div class="mini-row"><span class="n">平均响应</span><span class="v">${m.avg_duration_fmt || "—"}</span></div>
          <div class="mini-row"><span class="n">首 token</span><span class="v">${m.ttft_p50_fmt || "—"}</span></div>
          <div class="mini-row"><span class="n">生成速度</span><span class="v"${m.speed_n ? ` title="可信样本 ${m.speed_n} 条"` : ""}>${fmtSpeed(m.speed_p50)}</span></div>
          ${costRowHtml(m)}
        </div>
        <div class="rank-detail-title">主要会话</div>
        <div class="rank-detail-list">
        ${
          sessions.length
            ? sessions
                .map(
                  (s) =>
                    `<div class="mini-row" data-session="${escapeHtml(s.id)}" style="cursor:pointer"><span class="n" title="${escapeHtml(s.title)}">${escapeHtml(s.title)}</span><span class="v">${s.fmt}</span></div>`
                )
                .join("")
            : `<div class="mini-row"><span class="n">无</span></div>`
        }
        </div>
      </div>`;
  }

  function renderProjects(projects) {
    const el = $("#project-list");
    if (!el) return;
    state.rankProjects = projects;
    if (!projects.length) {
      el.innerHTML = `<div style="color:var(--text-3);font-size:12px;padding:16px 0">暂无数据</div>`;
      return;
    }
    const sorted = sortRankItems(projects, state.projectSort);
    const limit = state.projectLimit > 0 ? state.projectLimit : sorted.length;
    el.innerHTML = sorted
      .slice(0, limit)
      .map((p) => {
        const open = state.openProject === p.name;
        return rankRow({
          name: p.name,
          meta: `${p.fmt} · ${formatShare(p.share)} · 命中 ${p.cache_hit}%`,
          pct: p.share,
          sub: `${p.sessions} 会话 · ${p.turns} 轮${p.path ? " · " + shortPath(p.path) : ""}`,
          id: p.name,
          kind: "project",
          open,
          detail: open ? renderProjectDetail(p) : "",
        });
      })
      .join("");

    bindRankEvents(el, "project", projects);
    bindDayDetailHover(el);
  }

  function renderProjectDetail(p) {
    const models = p.models || [];
    const sessions = p.top_sessions || [];
    return `
      <div class="rank-detail">
        <div class="rank-detail-head">
          <span class="rank-detail-title">模型分布</span>
          <button type="button" class="rank-detail-close" data-collapse="1" aria-label="收起">×</button>
        </div>
        <div class="rank-detail-grid">
        ${
          models.length
            ? models
                .slice(0, 8)
                .map(
                  (m) =>
                    `<div class="mini-row" data-model="${escapeHtml(m.model)}" data-tokens="${m.tokens}" data-share="${m.share}" data-turns="${m.turns || 0}" data-input="${m.input || 0}" data-output="${m.output || 0}" data-cache="${m.cache || 0}" data-cache-hit="${m.cache_hit || 0}" style="cursor:default"><span class="n">${escapeHtml(m.model)}</span><span class="v">${formatTok(m.tokens)} · ${m.share}%</span></div>`
                )
                .join("")
            : `<div class="mini-row"><span class="n">无</span></div>`
        }
        </div>
        <div class="rank-detail-title">主要会话</div>
        <div class="rank-detail-list">
        ${
          sessions.length
            ? sessions
                .map(
                  (s) =>
                    `<div class="mini-row" data-session="${escapeHtml(s.id)}" style="cursor:pointer"><span class="n" title="${escapeHtml(s.title)}">${escapeHtml(s.title)}</span><span class="v">${s.fmt} · ${s.turns} 轮</span></div>`
                )
                .join("")
            : `<div class="mini-row"><span class="n">无</span></div>`
        }
        </div>
      </div>`;
  }

  function renderProviders(providers) {
    const el = $("#provider-list");
    if (!el) return;
    state.rankProviders = providers;
    const chip = $("#provider-count-chip");
    if (chip) chip.textContent = providers.length ? `${providers.length} 个` : "—";
    if (!providers.length) {
      el.innerHTML = `<div style="color:var(--text-3);font-size:12px;padding:16px 0">暂无数据</div>`;
      return;
    }
    el.innerHTML = providers
      .map((p, i) => {
        const open = state.openProvider === p.provider;
        return rankRow({
          name: p.provider,
          meta: `${p.fmt} · ${formatShare(p.share)} · 命中 ${p.cache_hit}%`,
          pct: p.share,
          sub: `${p.models_count} 模型 · ${p.sessions} 会话 · ${p.turns} 轮 · p50 ${p.p50_duration_fmt}`,
          fillClass: `model-${i % 4}`,
          id: p.provider,
          kind: "provider",
          open,
          detail: open ? renderProviderDetail(p) : "",
        });
      })
      .join("");

    bindRankEvents(el, "provider", providers);
  }

  function renderProviderDetail(p) {
    const models = p.models || [];
    const sessions = p.top_sessions || [];
    return `
      <div class="rank-detail">
        <div class="rank-detail-head">
          <span class="rank-detail-title">指标</span>
          <button type="button" class="rank-detail-close" data-collapse="1" aria-label="收起">×</button>
        </div>
        <div class="rank-detail-grid">
          <div class="mini-row"><span class="n">请求 / 次均</span><span class="v">${exact(p.turns || 0)} 次/${p.avg_fmt || "0"}</span></div>
          <div class="mini-row"><span class="n">入/出/缓存</span><span class="v" title="出 = 输出 ${formatTok(p.output)} + 推理 ${formatTok(p.reasoning)}（对齐官方口径）">${formatTok(p.input)} / ${fmtOut(p.output, p.reasoning)} / ${formatTok(p.cache)}</span></div>
          <div class="mini-row"><span class="n">命中率</span><span class="v">${p.cache_hit}%</span></div>
          <div class="mini-row"><span class="n">响应 p50 / 均值</span><span class="v">${p.p50_duration_fmt || "—"} / ${p.avg_duration_fmt || "—"}</span></div>
          <div class="mini-row"><span class="n">首 token</span><span class="v">${p.ttft_p50_fmt || "—"}</span></div>
          <div class="mini-row"><span class="n">生成速度</span><span class="v"${p.speed_n ? ` title="可信样本 ${p.speed_n} 条"` : ""}>${fmtSpeed(p.speed_p50)}</span></div>
          ${providerCostRowHtml(p)}
          <div class="mini-row"><span class="n">会话</span><span class="v">${p.sessions || 0}</span></div>
          <div class="mini-row"><span class="n">最近</span><span class="v">${escapeHtml(p.last_label || "—")}</span></div>
        </div>
        <div class="rank-detail-title">模型分布</div>
        <div class="rank-detail-grid">
        ${
          models.length
            ? models
                .slice(0, 8)
                .map(
                  (m) =>
                    `<div class="mini-row"><span class="n" title="${escapeHtml(m.model)}">${escapeHtml(m.model)}</span><span class="v">${m.fmt} · ${m.share}%</span></div>`
                )
                .join("")
            : `<div class="mini-row"><span class="n">无</span></div>`
        }
        </div>
        <div class="rank-detail-title">主要会话</div>
        <div class="rank-detail-list">
        ${
          sessions.length
            ? sessions
                .map(
                  (s) =>
                    `<div class="mini-row" data-session="${escapeHtml(s.id)}" style="cursor:pointer"><span class="n" title="${escapeHtml(s.title)}">${escapeHtml(s.title)}</span><span class="v">${s.fmt}</span></div>`
                )
                .join("")
            : `<div class="mini-row"><span class="n">无</span></div>`
        }
        </div>
      </div>`;
  }

  // ── token composition ─────────────────────────────────────
  const COMP_SEGMENTS = [
    { key: "input", label: "输入", color: "var(--blue)" },
    { key: "output", label: "输出", color: "var(--violet)" },
    { key: "reasoning", label: "推理", color: "var(--accent)" },
    { key: "cache_read", label: "缓存读", color: "var(--cyan)" },
    { key: "cache_write", label: "缓存写", color: "var(--ok, #4f9e6e)" },
  ];

  function renderComposition(data) {
    const bar = $("#composition-bar");
    const legend = $("#composition-legend");
    if (!bar || !legend) return;
    const c = data.composition || {};
    const total = c.total || 1;
    const parts = COMP_SEGMENTS.map((s) => ({
      ...s,
      value: c[s.key] || 0,
      pct: c[`${s.key}_pct`] ?? (c[s.key] ? Math.round((c[s.key] / total) * 1000) / 10 : 0),
      fmt: c[`${s.key}_fmt`] || formatTok(c[s.key] || 0),
    }));
    bar.innerHTML = parts
      .filter((p) => p.value > 0)
      .map(
        (p) =>
          `<i class="comp-seg" style="width:${Math.max(p.pct > 0 ? 1.2 : 0, p.pct)}%;background:${p.color}" title="${escapeHtml(p.label)} ${p.fmt} · ${p.pct}%"></i>`
      )
      .join("");
    legend.innerHTML = parts
      .map(
        (p) => `
      <div class="comp-item" title="${escapeHtml(p.label)} ${p.fmt}">
        <i class="comp-dot" style="background:${p.color}"></i>
        <span class="comp-label">${escapeHtml(p.label)}</span>
        <span class="comp-val">${p.fmt}</span>
        <span class="comp-pct">${p.pct}%</span>
      </div>`
      )
      .join("");
    const sub = $("#composition-sub");
    if (sub) sub.textContent = data.range_label ? `${data.range_label} · 输入 / 输出 / 推理 / 缓存` : "输入 / 输出 / 推理 / 缓存";
  }

  // ── Provider / Models 占比饼图 ────────────────────────────
  function cssVar(name, fallback) {
    const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return v || fallback;
  }

  function chartColor(i) {
    if (i === 0) return cssVar("--accent", CHART_PALETTE[0]);
    return CHART_PALETTE[i % CHART_PALETTE.length];
  }

  function renderDonut(svgId, legendId, totalId, chipId, subId, items, rangeLabel, totalTokens) {
    const svg = $(svgId);
    const legend = $(legendId);
    const totalEl = $(totalId);
    const chip = $(chipId);
    const sub = $(subId);
    if (!svg || !legend) return;

    const list = (items || [])
      .map((it) => ({
        name: it.label,
        value: it.value || 0,
      }))
      .filter((x) => x.value > 0)
      .sort((a, b) => b.value - a.value);

    const sum = list.reduce((a, x) => a + x.value, 0) || totalTokens || 0;
    if (totalEl) totalEl.textContent = sum ? formatTok(sum) : "—";
    if (chip) chip.textContent = list.length ? `${list.length} 个` : "—";
    if (sub) sub.textContent = rangeLabel || "";

    if (!list.length) {
      svg.innerHTML = "";
      legend.innerHTML = `<div class="donut-empty">暂无数据</div>`;
      return;
    }

    // 保留前 7 项，其余合并为「其他」
    const TOP = 7;
    let shown = list.slice(0, TOP);
    if (list.length > TOP) {
      const rest = list.slice(TOP).reduce((a, x) => a + x.value, 0);
      if (rest > 0) shown = shown.concat([{ name: "其他", value: rest, isOther: true }]);
    }

    const total = shown.reduce((a, x) => a + x.value, 0) || 1;
    const R = 42;
    const C = 2 * Math.PI * R;
    const otherColor = cssVar("--text-3", "#6d7f94");
    let offset = 0;
    const arcs = shown.map((seg, i) => {
      const pct = seg.value / total;
      const len = Math.max(pct * C, pct > 0 ? 1.2 : 0);
      const color = seg.isOther ? otherColor : chartColor(i);
      const el = `<circle class="donut-arc" data-i="${i}" cx="60" cy="60" r="${R}" fill="none" stroke="${color}" stroke-width="14" stroke-dasharray="${len} ${C - len}" stroke-dashoffset="${-offset}" transform="rotate(-90 60 60)" stroke-linecap="butt"><title>${escapeHtml(seg.name)} ${escapeHtml(formatTok(seg.value))} · ${Math.round(pct * 1000) / 10}%</title></circle>`;
      offset += len;
      return el;
    });

    // 底圈
    svg.innerHTML =
      `<circle cx="60" cy="60" r="${R}" fill="none" stroke="${cssVar("--surface-2", "#182230")}" stroke-width="14"></circle>` + arcs.join("");

    legend.innerHTML = shown
      .map((seg, i) => {
        const pct = Math.round((seg.value / total) * 1000) / 10;
        const color = seg.isOther ? otherColor : chartColor(i);
        return `
      <div class="donut-legend-item" data-i="${i}" title="${escapeHtml(seg.name)} ${escapeHtml(formatTok(seg.value))}">
        <i class="sw" style="background:${color}"></i>
        <span class="nm">${escapeHtml(seg.name)}</span>
        <span class="vl">${escapeHtml(formatTok(seg.value))}</span>
        <span class="pc">${pct}%</span>
      </div>`;
      })
      .join("");

    const wrap = svg.closest(".donut-wrap");
    if (!wrap || wrap.dataset.bound === "1") return;
    wrap.dataset.bound = "1";
    const setHot = (idx) => {
      const arcs = wrap.querySelectorAll(".donut-arc");
      const rows = wrap.querySelectorAll(".donut-legend-item");
      if (idx == null) {
        wrap.classList.remove("is-dimming");
        arcs.forEach((a) => a.classList.remove("is-hot"));
        rows.forEach((r) => r.classList.remove("active"));
        return;
      }
      wrap.classList.add("is-dimming");
      arcs.forEach((a) => a.classList.toggle("is-hot", a.dataset.i === String(idx)));
      rows.forEach((r) => r.classList.toggle("active", r.dataset.i === String(idx)));
    };
    wrap.addEventListener("mouseover", (e) => {
      const row = e.target.closest("[data-i]");
      if (row) setHot(row.dataset.i);
    });
    wrap.addEventListener("mouseleave", () => setHot(null));
  }

  function renderSharePies(data) {
    const rangeLabel = data.range_label || "";
    renderDonut(
      "#provider-donut",
      "#provider-donut-legend",
      "#provider-donut-total",
      "#provider-pie-chip",
      "#provider-pie-sub",
      (data.by_provider || []).map((p) => ({ label: p.provider, value: p.tokens })),
      rangeLabel,
      data.totals?.tokens
    );
    renderDonut(
      "#model-donut",
      "#model-donut-legend",
      "#model-donut-total",
      "#model-pie-chip",
      "#model-pie-sub",
      (data.by_model || []).map((m) => ({ label: m.model, value: m.tokens })),
      rangeLabel,
      data.totals?.tokens
    );
  }

  // ── weekday × hour heatmap ────────────────────────────────
  function renderWeekdayHour(data) {
    const el = $("#wd-hour-grid");
    if (!el) return;
    const wh = data.weekday_hour;
    if (!wh || !wh.tokens) {
      el.innerHTML = `<div style="color:var(--text-3);font-size:12px;padding:12px 0">暂无数据</div>`;
      return;
    }
    const labels = wh.labels || ["一", "二", "三", "四", "五", "六", "日"];
    const maxV = wh.max || 1;
    let html = `<span></span>`;
    for (let h = 0; h < 24; h++) {
      html += `<span class="wd-hour-hour">${h % 3 === 0 ? h : ""}</span>`;
    }
    for (let w = 0; w < 7; w++) {
      html += `<span class="wd-hour-label">${labels[w]}</span>`;
      for (let h = 0; h < 24; h++) {
        const v = (wh.tokens[w] && wh.tokens[w][h]) || 0;
        const turns = (wh.turns[w] && wh.turns[w][h]) || 0;
        const pct = maxV ? Math.round((v / maxV) * 100) : 0;
        const lvl = heatLevel(pct);
        const tip = `周${labels[w]} ${h}:00–${h + 1}:00 · ${exact(v)} tokens · ${turns} 轮`;
        html += `<button type="button" class="wh-cell${v > 0 ? ` hm-l${lvl}` : ""}" title="${escapeHtml(tip)}" aria-label="${escapeHtml(tip)}"></button>`;
      }
    }
    el.innerHTML = html;
    const sub = $("#wdhour-sub");
    if (sub) sub.textContent = data.range_label ? `${data.range_label} · 周几 × 小时` : "周几 × 小时";
  }

  function bindRankEvents(el, kind, items) {
    const rerender = () => {
      if (kind === "model") renderModels(currentRankModels());
      else if (kind === "provider") renderProviders(currentRankProviders());
      else renderProjects(currentRankProjects());
    };
    const closeOpen = () => {
      if (kind === "model") setOpenModel(null);
      else if (kind === "provider") setOpenProvider(null);
      else setOpenProject(null);
      rerender();
    };
    el.querySelectorAll(".rank-row").forEach((row) => {
      const name = row.dataset.name;

      const toggle = () => {
        hideHoverCard();
        if (kind === "model") setOpenModel(state.openModel === name ? null : name);
        else if (kind === "provider") setOpenProvider(state.openProvider === name ? null : name);
        else setOpenProject(state.openProject === name ? null : name);
        rerender();
      };
      row.addEventListener("click", (e) => {
        if (e.target.closest("[data-collapse]")) {
          hideHoverCard();
          closeOpen();
          return;
        }
        if (e.target.closest("[data-session]")) {
          openDrawer(e.target.closest("[data-session]").dataset.session);
          return;
        }
        toggle();
      });
      row.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          toggle();
        }
      });
    });

    el.querySelectorAll("[data-session]").forEach((n) => {
      n.addEventListener("click", (e) => {
        e.stopPropagation();
        openDrawer(n.dataset.session);
      });
    });
  }

  // ── sessions ──────────────────────────────────────────────
  function populateModelFilter(data) {
    const sel = $("#session-model-filter");
    if (sel) {
      const models = (data.by_model || []).map((m) => m.model);
      const cur = state.modelFilter;
      sel.innerHTML =
        `<option value="">全部模型</option>` +
        models.map((m) => `<option value="${escapeHtml(m)}">${escapeHtml(m)}</option>`).join("");
      if (cur && models.includes(cur)) sel.value = cur;
      else {
        state.modelFilter = "";
        sel.value = "";
      }
    }
    const psel = $("#session-project-filter");
    if (psel) {
      const projects = (data.by_project || []).map((p) => p.name).filter(Boolean);
      const cur = state.projectFilter;
      psel.innerHTML =
        `<option value="">全部项目</option>` +
        projects.map((p) => `<option value="${escapeHtml(p)}">${escapeHtml(p)}</option>`).join("");
      if (cur && projects.includes(cur)) psel.value = cur;
      else {
        state.projectFilter = "";
        psel.value = "";
      }
    }
    const sortSel = $("#session-sort");
    if (sortSel) sortSel.value = state.sort || "last";
  }

  function filteredSessions() {
    let list = state.sessions.slice();
    const q = state.search.trim().toLowerCase();
    if (q) {
      list = list.filter((s) =>
        [s.title, s.project_name, s.directory, s.id, (s.models || []).map((m) => m.model).join(" ")]
          .join(" ")
          .toLowerCase()
          .includes(q)
      );
    }
    if (state.modelFilter) {
      list = list.filter((s) => (s.models || []).some((m) => m.model === state.modelFilter));
    }
    if (state.projectFilter) {
      list = list.filter((s) => s.project_name === state.projectFilter);
    }
    list = sortRankItems(list, state.sort);
    return list;
  }

  function renderSessions() {
    const tbody = $("#session-tbody");
    const empty = $("#session-empty");
    const foot = $("#table-foot");
    const moreBtn = $("#btn-more");
    if (!tbody) return;
    const all = filteredSessions();
    const limit = state.sessionLimit;
    const list = limit > 0 ? all.slice(0, limit) : all;

    if (!all.length) {
      tbody.innerHTML = "";
      if (empty) empty.hidden = false;
      if (foot) foot.hidden = true;
      return;
    }
    if (empty) empty.hidden = true;

    tbody.innerHTML = list
      .map((s) => {
        const models = (s.models || []).map((m) => m.model).join(" · ");
        return `
        <tr tabindex="0" data-id="${escapeHtml(s.id)}">
          <td>
            <div class="title-cell" title="${escapeHtml(s.title)}">${escapeHtml(s.title)}</div>
            <span class="sub-line">${escapeHtml(models)}</span>
          </td>
          <td class="proj-col" title="${escapeHtml(s.directory || "")}">${escapeHtml(s.project_name || "—")}</td>
          <td class="num">${exact(s.turns)}</td>
          <td class="num">${s.cache_hit ?? 0}%</td>
          <td class="num tok-col" style="color:var(--text);font-weight:600">${s.fmt}</td>
          <td class="bar-col">
            <div class="share-cell">
              <div class="mini-bar"><i style="width:${Math.min(100, Math.max(s.share > 0 ? 2 : 0, s.share || 0))}%"></i></div>
              <span class="share-num">${s.share ?? 0}%</span>
            </div>
          </td>
          <td class="num">${escapeHtml(s.last_label || "—")}</td>
        </tr>`;
      })
      .join("");

    tbody.querySelectorAll("tr").forEach((tr) => {
      const open = () => openDrawer(tr.dataset.id);
      tr.addEventListener("click", open);
      tr.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          open();
        }
      });
    });

    if (foot && moreBtn) {
      if (limit > 0 && all.length > limit) {
        foot.hidden = false;
        moreBtn.textContent = `显示更多（还有 ${all.length - limit} 条）`;
        moreBtn.onclick = () => {
          state.sessionLimit = 0;
          localStorage.setItem("mimo-ts-limit", "0");
          const sel = $("#session-limit");
          if (sel) sel.value = "0";
          renderSessions();
        };
      } else {
        foot.hidden = true;
      }
    }
  }

  // ── drawer ────────────────────────────────────────────────
  async function openDrawer(id) {
    if (!id) return;
    const drawer = $("#drawer");
    const backdrop = $("#drawer-backdrop");
    drawer?.classList.add("open");
    drawer?.setAttribute("aria-hidden", "false");
    if (backdrop) backdrop.hidden = false;
    document.documentElement.classList.add("scroll-locked");
    document.body.classList.add("scroll-locked");
    document.body.style.overflow = "hidden";
    document.documentElement.style.overflow = "hidden";

    const title = $("#drawer-title");
    const sub = $("#drawer-sub");
    const kpis = $("#drawer-kpis");
    const models = $("#drawer-models");
    const turns = $("#drawer-turns");
    if (title) title.textContent = "加载中…";
    if (sub) sub.textContent = "";
    if (kpis) kpis.innerHTML = "";
    if (models) models.innerHTML = "";
    if (turns) turns.innerHTML = `<div class="turn-item"><div class="t-model">加载中…</div></div>`;

    try {
      const d = await fetchJSON(`/api/session?id=${encodeURIComponent(id)}${filterQuery()}`);
      if (!d.ok) throw new Error(d.error || "加载失败");
      if (title) title.textContent = d.title || id;
      if (sub) sub.textContent = d.directory || id;
      if (kpis) {
        const t = d.totals;
        const nTurns = t.turns || 0;
        const avgFmt = formatTok(nTurns ? t.tokens / nTurns : 0);
        const cache = t.cache_read + t.cache_write;
        kpis.innerHTML = `
          <div class="dk"><div class="l">消耗</div><div class="v">${t.fmt}</div></div>
          <div class="dk"><div class="l">请求 / 次均</div><div class="v v-sm">${exact(nTurns)} 次/${avgFmt}</div></div>
          <div class="dk dk-io-desktop"><div class="l">入 / 出 / 缓存</div>
            <div class="v v-io">
              <span class="io-item"><em>入</em>${formatTok(t.input)}</span>
              <span class="io-item"><em>出</em>${fmtOut(t.output, t.reasoning)}</span>
              <span class="io-item"><em>缓存</em>${formatTok(cache)}</span>
            </div>
          </div>
          <div class="dk dk-hit-desktop"><div class="l">命中率</div><div class="v">${t.cache_hit}%</div></div>
          <div class="dk" title="发起本轮调用到模型首 token（含思考）；正文 = 到首个正文分片"><div class="l">首 token</div><div class="v">${t.ttft_p50_fmt || "—"}${t.ttft_text_p50_fmt && t.ttft_text_p50_fmt !== "—" ? ` <span class="t-dur">正文 ${escapeHtml(t.ttft_text_p50_fmt)}</span>` : ""}</div></div>
          <div class="dk"><div class="l">生成速度</div><div class="v">${t.speed_p50_fmt || "—"}</div></div>
          <div class="dk dk-io-mobile"><div class="l">入 / 出 / 缓存 · 命中率</div>
            <div class="v v-io">
              <span class="io-item"><em>入</em>${formatTok(t.input)}</span>
              <span class="io-item"><em>出</em>${fmtOut(t.output, t.reasoning)}</span>
              <span class="io-item"><em>缓存</em>${formatTok(cache)}</span>
              <span class="io-item"><em>命中</em>${t.cache_hit}%</span>
            </div>
          </div>`;
      }
      if (models) {
        const ms = d.models || [];
        const pvs = d.providers || [];
        const provHtml = pvs.length
          ? `<div class="drawer-prov-row">${pvs
              .map(
                (p) =>
                  `<span class="prov-chip" title="${escapeHtml(p.model)} ${p.fmt} · ${p.share}%">${escapeHtml(p.model)} · ${p.share}%</span>`
              )
              .join("")}</div>`
          : "";
        models.innerHTML =
          provHtml +
          (ms
            .map((m, i) => {
              const color = MODEL_COLORS[i % MODEL_COLORS.length];
              return `
              <div class="drawer-model-row" data-model="${escapeHtml(m.model)}" data-tokens="${m.tokens}" data-share="${m.share}" data-turns="${m.turns || 0}" data-input="${m.input || 0}" data-output="${m.output || 0}" data-cache="${m.cache || 0}" data-cache-hit="${m.cache_hit || 0}">
                <div class="drawer-model-top">
                  <span class="n">${escapeHtml(m.model)}</span>
                  <span class="v">${m.fmt} · ${m.share}% · ${m.avg_fmt || "—"} · 命中 ${m.cache_hit ?? 0}%</span>
                </div>
                <div class="drawer-model-bar"><i style="width:${Math.min(100, Math.max(m.share > 0 ? 2 : 0, m.share || 0))}%;background:${color}"></i></div>
              </div>`;
            })
            .join("") || `<div style="color:var(--text-3);font-size:12px">无</div>`);
        bindDayDetailHover(models);
      }
      if (turns) {
        const all = d.turns || [];
        const hint = $("#drawer-turns-hint");
        const totalTurns = d.totals?.turns || all.length;
        if (hint) hint.textContent = all.length ? `显示最近 ${Math.min(50, all.length)} / ${exact(totalTurns)} 条` : "";
        const rows = all.slice().reverse().slice(0, 50);
        const legend = `
          <div class="turn-legend">
            <span class="leg"><i class="sw" style="background:var(--blue)"></i>入</span>
            <span class="leg"><i class="sw" style="background:var(--violet)"></i>出</span>
            <span class="leg"><i class="sw" style="background:var(--cyan)"></i>缓存</span>
          </div>`;
        turns.innerHTML =
          legend +
          (rows
            .map((t) => {
              const cache = (t.cache_read || 0) + (t.cache_write || 0);
              const sum = (t.total || 1) || 1;
              const pIn = ((t.input || 0) / sum) * 100;
              const pOut = (((t.output || 0) + (t.reasoning || 0)) / sum) * 100;
              const pCache = (cache / sum) * 100;
              const cr = t.cache_read || 0;
              const cw = t.cache_write || 0;
              const hit = cr + cw + (t.input || 0) > 0 ? Math.round((cr / (cr + cw + (t.input || 0))) * 100) : 0;
              return `
          <div class="turn-item">
            <div class="t-model">${escapeHtml(t.model)}${
              t.ttft_fmt && t.ttft_fmt !== "—" ? ` <span class="t-dur" title="首 token（含思考）">${escapeHtml(t.ttft_fmt)}</span>` : ""
            }${
              t.ttft_text_fmt && t.ttft_text_fmt !== "—" ? ` <span class="t-dur" title="首字（正文）">${escapeHtml(t.ttft_text_fmt)}</span>` : ""
            }${
              t.speed > 0 ? ` <span class="t-dur" title="生成速度">${fmtSpeed(t.speed)}</span>` : ""
            }${
              t.duration_fmt && t.duration_fmt !== "—" ? ` <span class="t-dur">${escapeHtml(t.duration_fmt)}</span>` : ""
            }</div>
            <div class="t-tok">${formatTok(t.total)} · 命中 ${hit}%</div>
            <div class="t-bar" title="入/出/缓存 ${formatTok(t.input)} / ${fmtOut(t.output, t.reasoning)} / ${formatTok(cache)}">
              <i style="width:${pIn}%;background:var(--blue)"></i>
              <i style="width:${pOut}%;background:var(--violet)"></i>
              <i style="width:${pCache}%;background:var(--cyan)"></i>
            </div>
            <div class="t-io">入/出/缓存 ${formatTok(t.input)} / ${fmtOut(t.output, t.reasoning)} / ${formatTok(cache)}</div>
            <div class="t-time">${escapeHtml(t.time_label)}</div>
          </div>`;
            })
            .join("") || `<div class="turn-item"><div class="t-model">无请求记录</div></div>`);
      }
    } catch (err) {
      if (turns) turns.innerHTML = `<div class="turn-item"><div class="t-model">加载失败：${escapeHtml(err.message)}</div></div>`;
    }
  }

  function closeDrawer() {
    const drawer = $("#drawer");
    const backdrop = $("#drawer-backdrop");
    drawer?.classList.remove("open");
    drawer?.setAttribute("aria-hidden", "true");
    if (backdrop) backdrop.hidden = true;
    document.documentElement.classList.remove("scroll-locked");
    document.body.classList.remove("scroll-locked");
    document.body.style.overflow = "";
    document.documentElement.style.overflow = "";
  }

  // ── insights ──────────────────────────────────────────────
  function renderInsights(data) {
    const el = $("#insight-grid");
    if (!el) return;
    const ins = data.insights || {};
    const t = data.totals || {};
    const cards = [
      {
        lbl: "峰值日",
        val: ins.peak_day ? ins.peak_day.fmt : "—",
        hint: ins.peak_day ? ins.peak_day.date : "该区间无消耗",
      },
      {
        lbl: "峰值时段",
        val: ins.peak_hour ? `${ins.peak_hour.hour}:00–${ins.peak_hour.hour + 1}:00` : "—",
        hint: ins.peak_hour ? ins.peak_hour.fmt : "该区间无消耗",
      },
      { lbl: "日均消耗", val: t.avg_daily_fmt || "—", hint: `${data.chart_days} 天平均` },
      {
        lbl: "最耗模型",
        val: ins.busiest_model?.model || "—",
        hint: ins.busiest_model ? `${ins.busiest_model.fmt} · ${ins.busiest_model.share}%` : "—",
      },
      {
        lbl: "最耗项目",
        val: ins.busiest_project?.name || "—",
        hint: ins.busiest_project ? `${ins.busiest_project.fmt} · ${ins.busiest_project.sessions} 会话` : "—",
      },
      {
        lbl: "工具调用占比",
        val: t.turns ? `${t.tool_call_pct ?? 0}%` : "—",
        hint: t.turns ? `${exact(t.tool_call_turns || 0)} / ${exact(t.turns)} 次请求带工具调用` : "—",
      },
    ];
    el.innerHTML = cards
      .map(
        (c) => `
      <div class="insight-card">
        <div class="lbl">${escapeHtml(c.lbl)}</div>
        <div class="val" title="${escapeHtml(c.val)}">${escapeHtml(c.val)}</div>
        <div class="hint" title="${escapeHtml(c.hint)}">${escapeHtml(c.hint)}</div>
      </div>`
      )
      .join("");
  }

  // ── range / refresh ───────────────────────────────────────
  function setRange(range) {
    state.range = range;
    localStorage.setItem("mimo-ts-range", range);
    setOpenModel(null);
    setOpenProject(null);
    // 切范围时清掉日历选中，避免时段活跃在「区间汇总 / 单日」之间来回闪
    state.selectedDayDates = [];
    state.selectedHours = [];
    persistDaySelection();
    persistHourSelection();
    state.hourlyDay = null;
    state.hourlyReqId += 1;
    const dayBox = $("#day-detail");
    if (dayBox) {
      dayBox.classList.remove("open");
      dayBox.hidden = true;
    }
    const hourBox = $("#hour-detail");
    if (hourBox) {
      hourBox.classList.remove("open");
      hourBox.hidden = true;
    }
    $$(".hm-cell.selected").forEach((c) => c.classList.remove("selected"));
    $$(".hour-col.selected").forEach((c) => c.classList.remove("selected"));
    $$(".range-tab").forEach((b) => {
      const on = b.dataset.range === range;
      b.classList.toggle("active", on);
      b.setAttribute("aria-selected", on ? "true" : "false");
    });
    // 点击瞬间就进入动画态，数据到达后直接从旧高度过渡
    const chartEl = $("#hourly-chart");
    chartEl?.classList.add("animate");
    loadOverview().finally(() => {
      prefetchRanges();
    });
  }

  function startAutoRefresh() {
    stopAutoRefresh();
    if (!state.autoRefresh) return;
    const ms = Math.max(5, Number(state.refreshSec) || 15) * 1000;
    state.timer = setInterval(() => {
      if (document.hidden) return;
      loadOverview();
    }, ms);
  }

  function stopAutoRefresh() {
    if (state.timer) {
      clearInterval(state.timer);
      state.timer = null;
    }
  }

  function setRefreshInterval(sec) {
    const n = Number(sec);
    if (![5, 10, 15, 30, 60].includes(n)) return;
    state.refreshSec = n;
    localStorage.setItem("mimo-ts-refresh", String(n));
    if (state.autoRefresh) startAutoRefresh();
    const foot = $("#footer-meta");
    if (foot) foot.textContent = `数据来自归档 ∪ 本机 mimocode.db · 自动刷新 ${n}s`;
    const pill = $("#live-pill");
    if (pill) pill.title = state.autoRefresh ? `在线 · ${n} 秒自动刷新` : "已暂停";
  }

  function setShiftMulti(on) {
    state.shiftMulti = !!on;
    localStorage.setItem("mimo-ts-shift-multi", on ? "1" : "0");
  }

  function setFollowSystem(on) {
    state.followSystem = !!on;
    localStorage.setItem("mimo-ts-follow-system", on ? "1" : "0");
    if (on) {
      localStorage.removeItem("mimo-ts-theme");
      state.theme = systemTheme();
    } else if (!localStorage.getItem("mimo-ts-theme")) {
      localStorage.setItem("mimo-ts-theme", state.theme);
    }
    applyTheme();
  }

  function syncSettingsControls() {
    const refresh = $("#set-refresh");
    if (refresh) refresh.value = String(state.refreshSec);
    const shift = $("#set-shift-multi");
    if (shift) shift.checked = state.shiftMulti;
    refreshThemeModeSeg();
    const accentName = $("#accent-name");
    const cur = ACCENTS.find((x) => x.id === state.accent) || ACCENTS[0];
    if (accentName) accentName.textContent = cur.name;
    $$("#accent-swatches .accent-swatch").forEach((el) => {
      const on = el.dataset.accent === state.accent;
      el.classList.toggle("active", on);
      el.setAttribute("aria-checked", on ? "true" : "false");
    });
    const pin = $("#price-default-in");
    if (pin) pin.value = String(state.costPrices.default.in);
    const pout = $("#price-default-out");
    if (pout) pout.value = String(state.costPrices.default.out);
    const pcache = $("#price-default-cache");
    if (pcache) pcache.value = String(state.costPrices.default.cache);
    renderPriceRows();
  }

  function priceNumHtml(cls, value, label, extra = "") {
    const v = value == null || value === "" ? "" : ` value="${escapeHtml(String(value))}"`;
    return `
      <div class="price-num">
        <input class="${cls}" type="number" min="0" step="0.001"${v} ${extra} aria-label="${escapeHtml(label)}" />
        <span class="price-spin">
          <button type="button" class="spin-btn" data-spin="up" tabindex="-1" aria-label="增加${escapeHtml(label)}">
            <svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 7.5L6 4l3.5 3.5"/></svg>
          </button>
          <button type="button" class="spin-btn" data-spin="down" tabindex="-1" aria-label="减少${escapeHtml(label)}">
            <svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 4.5L6 8l3.5-3.5"/></svg>
          </button>
        </span>
      </div>`;
  }

  function renderPriceRows() {
    const wrap = $("#price-model-rows");
    if (!wrap) return;
    const dl = $("#model-id-list");
    if (dl) {
      const known = (state.data?.by_model || []).map((m) => m.model);
      dl.innerHTML = known.map((n) => `<option value="${escapeHtml(n)}"></option>`).join("");
    }
    const models = state.costPrices.models || {};
    wrap.innerHTML = Object.entries(models)
      .map(
        ([id, p]) => `
        <div class="price-row">
          <input class="price-model-id" list="model-id-list" value="${escapeHtml(id)}" placeholder="模型 ID" />
          ${priceNumHtml("price-in", p.in, "输入单价")}
          ${priceNumHtml("price-out", p.out, "输出单价")}
          ${priceNumHtml("price-cache", p.cache, "缓存命中单价")}
          <button type="button" class="btn icon price-remove" aria-label="删除该模型单价">×</button>
        </div>`
      )
      .join("");
  }

  function toggleAutoRefresh() {
    state.autoRefresh = !state.autoRefresh;
    const pill = $("#live-pill");
    const label = $("#live-label");
    if (pill) pill.classList.toggle("paused", !state.autoRefresh);
    if (label) label.textContent = state.autoRefresh ? "在线" : "已暂停";
    if (state.autoRefresh) startAutoRefresh();
    else stopAutoRefresh();
  }

  // ── events ────────────────────────────────────────────────
  function bindEvents() {
    // Shift 多选时禁止浏览器文本选择 / 拖选
    const blockSelect = (e) => {
      if (e.shiftKey) e.preventDefault();
    };
    const heatEl = $("#heatmap-grid");
    const hourEl = $("#hourly-chart");
    heatEl?.addEventListener("mousedown", blockSelect);
    hourEl?.addEventListener("mousedown", blockSelect);
    // 点击柱子时不要抢焦点，避免 outline 闪一下像变粗
    hourEl?.addEventListener("mousedown", (e) => {
      if (e.target.closest(".hour-col")) e.preventDefault();
    });
    heatEl?.addEventListener("mousedown", (e) => {
      if (e.target.closest(".hm-cell")) e.preventDefault();
    });
    heatEl?.addEventListener("selectstart", (e) => e.preventDefault());
    hourEl?.addEventListener("selectstart", (e) => e.preventDefault());
    document.addEventListener("mouseup", () => {
      try {
        window.getSelection()?.removeAllRanges();
      } catch (_) {}
    });

    $$(".range-tab").forEach((btn) => {
      btn.addEventListener("click", () => setRange(btn.dataset.range));
    });

    $("#btn-refresh")?.addEventListener("click", async () => {
      try {
        await fetch("/api/refresh", { credentials: "same-origin" });
      } catch (_) {}
      loadOverview();
    });

    $("#btn-export")?.addEventListener("click", () => {
      window.open(`/api/export.csv?range=${encodeURIComponent(state.range)}${filterQuery()}`, "_blank");
    });

    $("#btn-theme")?.addEventListener("click", toggleTheme);

    const settingsModal = $("#settings-modal");
    const settingsBackdrop = $("#settings-backdrop");
    const syncSessionBar = async () => {
      const title = $(".set-session-title");
      const sub = $(".set-session-sub");
      const actions = $(".set-session-actions");
      try {
        const res = await fetch("/api/auth", { cache: "no-store", credentials: "same-origin" });
        const d = await res.json();
        if (!d.enabled) {
          if (title) title.textContent = "本机模式";
          if (sub) sub.textContent = "未启用访问密码，打开即用";
          if (actions) actions.hidden = true;
        } else {
          if (title) title.textContent = "已登录";
          if (sub) sub.textContent = "当前浏览器会话有效";
          if (actions) actions.hidden = false;
        }
      } catch (_) {}
    };
    const openSettings = () => {
      if (!settingsModal || !settingsBackdrop) return;
      settingsModal.classList.add("open");
      settingsModal.setAttribute("aria-hidden", "false");
      settingsBackdrop.hidden = false;
      const msg = $("#password-msg");
      if (msg) {
        msg.textContent = "";
        msg.className = "settings-msg";
      }
      // 默认收起改密区
      const card = $("#password-card");
      if (card) card.hidden = true;
      syncSettingsControls();
      syncSessionBar();
      $("#settings-close")?.focus();
    };
    const closeSettings = () => {
      if (!settingsModal || !settingsBackdrop) return;
      settingsModal.classList.remove("open");
      settingsModal.setAttribute("aria-hidden", "true");
      settingsBackdrop.hidden = true;
    };

    $("#btn-settings")?.addEventListener("click", openSettings);
    $("#settings-close")?.addEventListener("click", closeSettings);
    settingsBackdrop?.addEventListener("click", closeSettings);

    // 回到顶部
    const scrollTopBtn = $("#btn-scroll-top");
    const onScroll = () => {
      if (!scrollTopBtn) return;
      const show = window.scrollY > 420;
      scrollTopBtn.hidden = false;
      scrollTopBtn.classList.toggle("show", show);
    };
    window.addEventListener("scroll", debounce(onScroll, 80), { passive: true });
    onScroll();
    scrollTopBtn?.addEventListener("click", () => {
      window.scrollTo({ top: 0, behavior: "smooth" });
    });

    // KPI 点击复制数值
    $("#kpi-grid")?.addEventListener("click", async (e) => {
      const val = e.target.closest(".kpi-value");
      if (!val) return;
      const text = (val.textContent || "").trim();
      if (!text || text === "—") return;
      try {
        await navigator.clipboard.writeText(text);
        showToast(`已复制 ${text}`);
      } catch (_) {
        showToast("复制失败");
      }
    });

    $("#set-refresh")?.addEventListener("change", (e) => {
      setRefreshInterval(e.target.value);
    });
    $("#set-shift-multi")?.addEventListener("change", (e) => {
      setShiftMulti(e.target.checked);
    });

    // 明暗模式分段
    $("#theme-mode-seg")?.addEventListener("click", (e) => {
      const btn = e.target.closest(".seg-btn");
      if (!btn) return;
      setThemeMode(btn.dataset.mode);
    });

    // 主题色 swatches
    const swatchWrap = $("#accent-swatches");
    if (swatchWrap) {
      swatchWrap.innerHTML = ACCENTS.map(
        (a) =>
          `<button type="button" class="accent-swatch" role="radio" data-accent="${a.id}" aria-label="${a.name}" title="${a.name}" style="--sw:${a.dark}"></button>`
      ).join("");
      swatchWrap.addEventListener("click", (e) => {
        const btn = e.target.closest(".accent-swatch");
        if (btn) setAccent(btn.dataset.accent);
      });
    }

    // 设置分区导航
    const settingsBody = $(".settings-body");
    $("#settings-nav")?.addEventListener("click", (e) => {
      const btn = e.target.closest(".settings-nav-btn");
      if (!btn || !settingsBody) return;
      $$("#settings-nav .settings-nav-btn").forEach((b) => b.classList.toggle("active", b === btn));
      const target = document.getElementById(btn.dataset.target);
      if (target) {
        const top =
          target.getBoundingClientRect().top -
          settingsBody.getBoundingClientRect().top +
          settingsBody.scrollTop -
          8;
        settingsBody.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
      }
    });
    settingsBody?.addEventListener(
      "scroll",
      debounce(() => {
        const bodyTop = settingsBody.getBoundingClientRect().top;
        let current = null;
        $$("#settings-nav .settings-nav-btn").forEach((btn) => {
          const el = document.getElementById(btn.dataset.target);
          if (!el || el.hidden) return;
          if (el.getBoundingClientRect().top - bodyTop <= 24) current = btn;
        });
        if (current) {
          $$("#settings-nav .settings-nav-btn").forEach((b) => b.classList.toggle("active", b === current));
        }
      }, 80)
    );
    const saveCostPrices = () => {
      const num = (el, d) => {
        const n = Number(el && el.value);
        return Number.isFinite(n) && n >= 0 ? n : d;
      };
      const def = {
        in: num($("#price-default-in"), 0),
        out: num($("#price-default-out"), 0),
        cache: num($("#price-default-cache"), 0),
      };
      const models = {};
      $$("#price-model-rows .price-row").forEach((row) => {
        const id = (row.querySelector(".price-model-id")?.value || "").trim();
        if (!id) return;
        models[id] = {
          in: num(row.querySelector(".price-in"), 0),
          out: num(row.querySelector(".price-out"), 0),
          cache: num(row.querySelector(".price-cache"), 0),
        };
      });
      state.costPrices = { default: def, models };
      try {
        localStorage.setItem("mimo-ts-cost-prices-v2", JSON.stringify(state.costPrices));
      } catch (_) {}
      postServerSettings();
      if (state.data) renderKPI(state.data);
      renderModels(currentRankModels());
      renderProjects(currentRankProjects());
      renderProviders(currentRankProviders());
    };
    ["#price-default-in", "#price-default-out", "#price-default-cache"].forEach((sel) => {
      $(sel)?.addEventListener("change", saveCostPrices);
    });
    $("#price-model-rows")?.addEventListener("change", saveCostPrices);
    $("#price-model-rows")?.addEventListener("click", (e) => {
      const btn = e.target.closest(".price-remove");
      if (!btn) return;
      btn.closest(".price-row")?.remove();
      saveCostPrices();
    });
    $("#price-add")?.addEventListener("click", () => {
      const wrap = $("#price-model-rows");
      if (!wrap) return;
      const def = state.costPrices.default || { in: 3, out: 6, cache: 0.025 };
      const div = document.createElement("div");
      div.className = "price-row";
      div.innerHTML = `
        <input class="price-model-id" list="model-id-list" placeholder="模型 ID" />
        ${priceNumHtml("price-in", def.in, "输入单价")}
        ${priceNumHtml("price-out", def.out, "输出单价")}
        ${priceNumHtml("price-cache", def.cache, "缓存命中单价")}
        <button type="button" class="btn icon price-remove" aria-label="删除该模型单价">×</button>`;
      wrap.appendChild(div);
      div.querySelector(".price-model-id")?.focus();
    });

    // 自定义数字步进
    $("#set-card-cost")?.addEventListener("click", (e) => {
      const btn = e.target.closest(".spin-btn");
      if (!btn) return;
      e.preventDefault();
      const input = btn.closest(".price-num")?.querySelector("input");
      if (!input) return;
      if (btn.dataset.spin === "up") input.stepUp();
      else input.stepDown();
      input.dispatchEvent(new Event("change", { bubbles: true }));
    });
    syncSettingsControls();
    setRefreshInterval(state.refreshSec); // 同步页脚/标题文案

    $("#password-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const current = $("#pwd-current")?.value || "";
      const next = $("#pwd-next")?.value || "";
      const confirm = $("#pwd-confirm")?.value || "";
      const msg = $("#password-msg");
      const btn = $("#password-submit");
      const setMsg = (text, cls) => {
        if (!msg) return;
        msg.textContent = text;
        msg.className = "settings-msg" + (cls ? " " + cls : "");
      };

      if (next.length < 4) {
        setMsg("新密码至少 4 位", "err");
        return;
      }
      if (next !== confirm) {
        setMsg("两次输入的新密码不一致", "err");
        return;
      }

      if (btn) btn.disabled = true;
      setMsg("保存中…");
      try {
        const res = await fetch("/api/password", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ current, next }),
        });
        const data = await res.json().catch(() => ({}));
        if (res.status === 401) {
          setMsg(data.error || "当前密码错误", "err");
        } else if (!res.ok || !data.ok) {
          setMsg(data.error || "保存失败", "err");
        } else {
          setMsg("密码已更新", "ok");
          $("#pwd-current").value = "";
          $("#pwd-next").value = "";
          $("#pwd-confirm").value = "";
        }
      } catch (err) {
        setMsg("保存失败：" + err.message, "err");
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    $("#btn-logout")?.addEventListener("click", async () => {
      const btn = $("#btn-logout");
      if (btn) btn.disabled = true;
      try {
        await fetch("/api/logout", { method: "POST", credentials: "same-origin" });
      } catch (_) {}
      location.href = "/login";
    });

    $("#btn-goto-password")?.addEventListener("click", () => {
      const card = $("#password-card");
      if (card) card.hidden = false;
      $("#pwd-current")?.focus();
      card?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });

    $("#btn-cancel-password")?.addEventListener("click", () => {
      const card = $("#password-card");
      if (card) card.hidden = true;
      const form = $("#password-form");
      form?.reset();
      const msg = $("#password-msg");
      if (msg) {
        msg.textContent = "";
        msg.className = "settings-msg";
      }
    });

    $("#live-pill")?.addEventListener("click", toggleAutoRefresh);
    $("#drawer-close")?.addEventListener("click", closeDrawer);
    $("#drawer-backdrop")?.addEventListener("click", closeDrawer);
    // 遮罩上的滚轮/触摸不带动底层页面
    const backdrop = $("#drawer-backdrop");
    const blockScroll = (e) => {
      if ($("#drawer")?.classList.contains("open")) {
        e.preventDefault();
      }
    };
    backdrop?.addEventListener("wheel", blockScroll, { passive: false });
    backdrop?.addEventListener("touchmove", blockScroll, { passive: false });
    $("#drawer")?.addEventListener(
      "wheel",
      (e) => {
        e.stopPropagation();
      },
      { passive: true }
    );
    $("#day-detail-close")?.addEventListener("click", closeDayDetail);
    $("#hour-detail-close")?.addEventListener("click", closeHourDetail);

    $("#session-search")?.addEventListener(
      "input",
      debounce((e) => {
        state.search = e.target.value || "";
        renderSessions();
      }, 150)
    );

    $("#session-sort")?.addEventListener("change", (e) => {
      state.sort = e.target.value;
      localStorage.setItem("mimo-ts-sort", state.sort);
      renderSessions();
    });

    $("#session-model-filter")?.addEventListener("change", (e) => {
      state.modelFilter = e.target.value || "";
      renderSessions();
    });

    $("#session-project-filter")?.addEventListener("change", (e) => {
      state.projectFilter = e.target.value || "";
      renderSessions();
    });

    $("#session-limit")?.addEventListener("change", (e) => {
      state.sessionLimit = Number(e.target.value) || 0;
      localStorage.setItem("mimo-ts-limit", String(state.sessionLimit));
      renderSessions();
    });

    $("#model-limit")?.addEventListener("change", (e) => {
      state.modelLimit = Number(e.target.value) || 0;
      localStorage.setItem("mimo-ts-model-limit", String(state.modelLimit));
      renderModels(state.data?.by_model || []);
    });

    $("#model-sort")?.addEventListener("change", (e) => {
      state.modelSort = e.target.value;
      localStorage.setItem("mimo-ts-model-sort", state.modelSort);
      renderModels(state.data?.by_model || []);
    });

    $("#project-limit")?.addEventListener("change", (e) => {
      state.projectLimit = Number(e.target.value) || 0;
      localStorage.setItem("mimo-ts-project-limit", String(state.projectLimit));
      renderProjects(state.data?.by_project || []);
    });

    $("#project-sort")?.addEventListener("change", (e) => {
      state.projectSort = e.target.value;
      localStorage.setItem("mimo-ts-project-sort", state.projectSort);
      renderProjects(state.data?.by_project || []);
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        closeFilterPops();
        if ($("#settings-modal")?.classList.contains("open")) {
          closeSettings();
          return;
        }
      }
      if (e.target.matches("input, textarea, select")) return;
      if (e.key === "Escape") {
        if ($("#drawer")?.classList.contains("open")) closeDrawer();
        else if (state.openModel || state.openProject) {
          setOpenModel(null);
          setOpenProject(null);
          renderModels(currentRankModels());
          renderProjects(currentRankProjects());
        } else closeDayDetail();
      }
      if (e.key === "r" || e.key === "R") {
        fetch("/api/refresh", { credentials: "same-origin" }).then(() => loadOverview()).catch(() => loadOverview());
      }
      const map = { "1": "today", "2": "7", "3": "14", "4": "30", "5": "90", "6": "all" };
      if (map[e.key]) setRange(map[e.key]);
    });

    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) loadOverview();
    });
  }

  // ── boot ──────────────────────────────────────────────────
  function boot() {
    applyTheme();
    bindEvents();
    bindFilterEvents();
    $$(".range-tab").forEach((b) => {
      const on = b.dataset.range === state.range;
      b.classList.toggle("active", on);
      b.setAttribute("aria-selected", on ? "true" : "false");
    });
    const limitSel = $("#session-limit");
    if (limitSel) limitSel.value = String(state.sessionLimit || 0);
    const mSel = $("#model-limit");
    if (mSel) mSel.value = String(state.modelLimit || 0);
    const mSort = $("#model-sort");
    if (mSort) mSort.value = state.modelSort || "tokens";
    const pSel = $("#project-limit");
    if (pSel) pSel.value = String(state.projectLimit || 0);
    const pSort = $("#project-sort");
    if (pSort) pSort.value = state.projectSort || "tokens";
    if (!state.autoRefresh) {
      $("#live-pill")?.classList.add("paused");
      const label = $("#live-label");
      if (label) label.textContent = "已暂停";
    }
    loadServerSettings().finally(() => {
      loadOverview().finally(() => {
        prefetchRanges();
      });
    });
    loadHealth();
    startAutoRefresh();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
