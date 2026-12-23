/* Hansei Career Showcase — Zero-CDN Vanilla ES2022 Runtime
 * Reads window.HANSEI_TELEMETRY injected by ./data/telemetry.js (works on file://, localhost, GitHub Pages).
 */
(function () {
  "use strict";

  const DATA = window.HANSEI_TELEMETRY;
  if (!DATA || !Array.isArray(DATA.experiments)) {
    const main = document.getElementById("main-content");
    if (main) {
      main.innerHTML = '<div class="card alert-card"><h2>Telemetry Missing</h2><p>Run <code>python scripts/build_showcase_data.py</code> to generate <code>./data/telemetry.js</code>.</p></div>';
    }
    return;
  }

  const STORAGE_FONT_KEY = "hansei_showcase_font_px";
  const VALID_FONTS = [16, 18, 20, 22];

  const state = {
    activeTab: "overview",
    activeExpId: "test-04-servicenow-cutover",
    detectiveMode: false,
    detectiveStep: 1,
    archDetective: true,
    activeDiagram: "test-05",
    traceExpFilter: "all",
    traceCatFilter: "all",
    traceSearch: "",
    selectedTraceKey: null,
    selectedSpanIdx: 0,
    playbookFilter: "all",
    roi: {
      volume: 200000,
      allowlistPct: 80,
      gpus: 20,
      t4RatePerHr: 0.53,
      apiCostPer1k: 29,
    },
  };

  function esc(val) {
    return String(val == null ? "" : val)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function safeNum(val, fallback) {
    const n = Number(val);
    return Number.isFinite(n) ? n : fallback;
  }

  function fmtInt(n) {
    return Math.round(safeNum(n, 0)).toLocaleString("en-US");
  }

  function fmtPct(rate) {
    const n = safeNum(rate, 0) * 100;
    return n.toFixed(1) + "%";
  }

  function fmtUsd(dollars) {
    const d = safeNum(dollars, 0);
    if (d < 1) return "$" + d.toFixed(2);
    if (d < 100) return "$" + d.toFixed(2);
    return "$" + Math.round(d).toLocaleString("en-US");
  }

  function fmtDurationSec(sec) {
    const s = Math.max(0, safeNum(sec, 0));
    if (s < 1) return (s * 1000).toFixed(0) + " ms";
    if (s < 60) return s.toFixed(1) + " s";
    if (s < 3600) {
      const m = Math.floor(s / 60);
      const r = Math.round(s % 60);
      return m + "m " + String(r).padStart(2, "0") + "s";
    }
    if (s < 86400) {
      const h = s / 3600;
      return h.toFixed(h < 10 ? 1 : 0) + " hrs";
    }
    const d = s / 86400;
    return d.toFixed(1) + " days";
  }

  function fmtCu(val) {
    if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
    return Number(val).toFixed(2);
  }

  function getExperiment(id) {
    return DATA.experiments.find((e) => e.id === id) || DATA.experiments[0];
  }

  function isLiveVerified(exp) {
    return Boolean(exp && exp.is_live_verified);
  }

  function statusBadgeHtml(exp) {
    const label = String(exp.status_badge || "QUEUED");
    if (exp.is_live_verified) {
      return '<span class="badge badge-green">' + esc(label) + "</span>";
    }
    if (label.toUpperCase().indexOf("OFFLINE") !== -1) {
      return '<span class="badge badge-amber">' + esc(label) + "</span>";
    }
    return '<span class="badge badge-sky">' + esc(label) + "</span>";
  }

  function latestRunForExp(exp) {
    const runs = Array.isArray(exp.runs) ? exp.runs : [];
    const liveRuns = runs.filter((r) => r.mode !== "dry-run");
    if (liveRuns.length) return liveRuns[liveRuns.length - 1];
    return runs[runs.length - 1] || null;
  }

  function baselineRunForExp(exp) {
    const runs = Array.isArray(exp.runs) ? exp.runs : [];
    const liveRuns = runs.filter((r) => r.mode !== "dry-run");
    if (liveRuns.length) return liveRuns[0];
    return runs[0] || null;
  }

  /* -----------------------------------------------------------------------
   * Font Size Switcher (16/18/20/22px, persisted in localStorage)
   * --------------------------------------------------------------------- */
  function applyFontSize(px) {
    const valid = VALID_FONTS.indexOf(Number(px)) !== -1 ? Number(px) : 18;
    document.documentElement.style.setProperty("--base-font-size", valid + "px");
    const buttons = document.querySelectorAll(".font-btn");
    buttons.forEach((btn) => {
      const active = Number(btn.getAttribute("data-font-size")) === valid;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
    try {
      window.localStorage.setItem(STORAGE_FONT_KEY, String(valid));
    } catch (_) {
      /* ignore storage restrictions */
    }
  }

  function initFontSize() {
    let initial = 18;
    try {
      const stored = Number(window.localStorage.getItem(STORAGE_FONT_KEY));
      if (VALID_FONTS.indexOf(stored) !== -1) initial = stored;
    } catch (_) {
      initial = 18;
    }
    applyFontSize(initial);
    document.querySelectorAll(".font-btn").forEach((btn) => {
      btn.addEventListener("click", () => applyFontSize(Number(btn.getAttribute("data-font-size"))));
    });
  }

  /* -----------------------------------------------------------------------
   * Tab Navigation
   * --------------------------------------------------------------------- */
  function switchTab(tabId) {
    state.activeTab = tabId;
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      const active = btn.getAttribute("data-tab") === tabId;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === "panel-" + tabId);
    });
  }

  function initTabs() {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.getAttribute("data-tab")));
    });
    const printExec = document.getElementById("btn-print-exec");
    if (printExec) printExec.addEventListener("click", () => window.print());
    const printRepro = document.getElementById("btn-print-repro");
    if (printRepro) printRepro.addEventListener("click", () => window.print());
  }

  /* -----------------------------------------------------------------------
   * ROI Constants & Simulator (driven strictly by Test 4 raw receipts)
   * --------------------------------------------------------------------- */
  function getRoiConstants() {
    const c = DATA.roi_constants || {};
    return {
      v1SecPerWave: Math.max(0.01, safeNum(c.v1_sec_per_wave, 17.255)),
      v4SecPerWave: Math.max(0.01, safeNum(c.v4_sec_per_wave, 2.387)),
      v5ColdJitSec: Math.max(0, safeNum(c.v5_cold_jit_sec, 68.286)),
      v5SteadySecPerScanned: Math.max(0.01, safeNum(c.v5_steady_sec_per_scanned_wave, 1.994)),
      v1TotalCalls: Math.max(1, safeNum(c.v1_total_llm_calls, 255)),
      v4TotalCalls: Math.max(1, safeNum(c.v4_total_llm_calls, 64)),
      v5TotalCalls: Math.max(1, safeNum(c.v5_total_llm_calls, 20)),
      v5TotalCases: Math.max(1, safeNum(c.v5_total_cases, 50)),
      v5ZeroLlmWaves: Math.max(0, safeNum(c.v5_zero_llm_waves, 30)),
      v1PassRate: safeNum(c.v1_pass_rate, 0),
      v4PassRate: safeNum(c.v4_pass_rate, 1),
      v5PassRate: safeNum(c.v5_pass_rate, 1),
    };
  }

  function computeRoiMetrics() {
    const k = getRoiConstants();
    const vol = Math.min(1000000, Math.max(1000, safeNum(state.roi.volume, 200000)));
    const allowPct = Math.min(95, Math.max(0, safeNum(state.roi.allowlistPct, 80)));
    const gpus = Math.min(20, Math.max(1, Math.round(safeNum(state.roi.gpus, 20))));
    const t4Rate = Math.min(5, Math.max(0.05, safeNum(state.roi.t4RatePerHr, 0.53)));
    const c = DATA.roi_constants || {};
    const v5CallsPerWave = k.v5TotalCalls / k.v5TotalCases;
    const apiDefaultFromConstants =
      (safeNum(c.avg_input_tokens_per_llm_call, 1400) / 1000) * safeNum(c.closed_api_cost_per_1k_input_usd, 0.0025) +
      (safeNum(c.avg_output_tokens_per_llm_call, 220) / 1000) * safeNum(c.closed_api_cost_per_1k_output_usd, 0.01);
    const derivedApiPer1k = Math.round(apiDefaultFromConstants * (k.v1TotalCalls / k.v5TotalCases) * 1000);
    const apiPer1k = Math.min(500, Math.max(1, safeNum(state.roi.apiCostPer1k, derivedApiPer1k || 29)));

    const novelFraction = 1 - allowPct / 100;
    const scannedWaves = vol * novelFraction;

    const v1CallsPerWave = k.v1TotalCalls / k.v5TotalCases;
    const v4CallsPerWave = k.v4TotalCalls / k.v5TotalCases;

    const v1TotalCalls = vol * v1CallsPerWave;
    const v4TotalCalls = vol * v4CallsPerWave;
    const v5TotalCalls = scannedWaves;

    const v1Wall1x = vol * k.v1SecPerWave;
    const v4Wall1x = vol * k.v4SecPerWave;
    const v5Wall1x = scannedWaves * k.v5SteadySecPerScanned;

    const v1WallFleet = v1Wall1x / gpus;
    const v4WallFleet = v4Wall1x / gpus;
    const v5WallFleet = v5Wall1x / gpus + (scannedWaves > 0 ? k.v5ColdJitSec : 0);

    const v1Cost = (v1Wall1x / 3600) * t4Rate;
    const v4Cost = (v4Wall1x / 3600) * t4Rate;
    const v5Cost = ((v5Wall1x + (scannedWaves > 0 ? k.v5ColdJitSec * gpus : 0)) / 3600) * t4Rate;
    const apiCost = (vol / 1000) * apiPer1k;

    const v5TotalWithJit = v5Wall1x + (scannedWaves > 0 ? k.v5ColdJitSec : 0);
    const speedupVsV1 = v5TotalWithJit > 0 ? v1Wall1x / v5TotalWithJit : v1Wall1x / Math.max(0.01, k.v5SteadySecPerScanned);
    const callsEliminated = Math.max(0, v1TotalCalls - v5TotalCalls);
    const savingsVsApi = Math.max(0, apiCost - v5Cost);
    const savingsPctVsApi = apiCost > 0 ? (savingsVsApi / apiCost) * 100 : 0;

    return {
      k,
      vol,
      allowPct,
      gpus,
      t4Rate,
      apiPer1k,
      v5CallsPerWave,
      novelFraction,
      scannedWaves,
      v1: { calls: v1TotalCalls, perWave: k.v1SecPerWave, wall1x: v1Wall1x, wallFleet: v1WallFleet, cost: v1Cost },
      v4: { calls: v4TotalCalls, perWave: k.v4SecPerWave, wall1x: v4Wall1x, wallFleet: v4WallFleet, cost: v4Cost },
      v5: {
        calls: v5TotalCalls,
        perWave: novelFraction * k.v5SteadySecPerScanned,
        wall1x: v5Wall1x,
        wallFleet: v5WallFleet,
        cost: v5Cost,
      },
      api: { cost: apiCost },
      speedupVsV1,
      callsEliminated,
      savingsVsApi,
      savingsPctVsApi,
    };
  }

  function renderRoi() {
    const m = computeRoiMetrics();
    const volOut = document.getElementById("roi-volume-out");
    const allowOut = document.getElementById("roi-allowlist-out");
    const gpuOut = document.getElementById("roi-gpus-out");
    const rateOut = document.getElementById("roi-t4-rate-out");
    const apiOut = document.getElementById("roi-api-cost-out");
    if (volOut) volOut.textContent = fmtInt(m.vol);
    if (allowOut) allowOut.textContent = m.allowPct + "%";
    if (gpuOut) gpuOut.textContent = m.gpus + "× T4";
    if (rateOut) rateOut.textContent = "$" + m.t4Rate.toFixed(2);
    if (apiOut) apiOut.textContent = "$" + m.apiPer1k.toFixed(2);

    const constStrip = document.getElementById("roi-constants-strip");
    if (constStrip) {
      constStrip.innerHTML =
        '<span class="meta-pill">v1 raw: ' + m.k.v1SecPerWave.toFixed(3) + " s/wave (" + fmtInt(m.k.v1TotalCalls) + " calls / 50)</span>" +
        '<span class="meta-pill">v4 raw: ' + m.k.v4SecPerWave.toFixed(3) + " s/wave (" + fmtInt(m.k.v4TotalCalls) + " calls / 50)</span>" +
        '<span class="meta-pill">v5 steady: ' + m.k.v5SteadySecPerScanned.toFixed(3) + " s/scanned wave · 0.0 ms allowlist</span>" +
        '<span class="meta-pill">v5 cold JIT (1st call): ' + m.k.v5ColdJitSec.toFixed(1) + " s (included in fleet &amp; speedup)</span>";
    }

    const summaryCards = document.getElementById("roi-summary-cards");
    if (summaryCards) {
      summaryCards.innerHTML =
        '<div class="kpi-card"><div class="kpi-label">Architectmaxx Fleet Time</div><div class="kpi-value accent-green">' + esc(fmtDurationSec(m.v5.wallFleet)) + '</div><div class="kpi-sub">' + m.gpus + "× T4 · vs " + esc(fmtDurationSec(m.v1.wallFleet)) + " naive</div></div>" +
        '<div class="kpi-card"><div class="kpi-label">Speedup vs Naive v1 (incl. JIT)</div><div class="kpi-value accent-sky">' + m.speedupVsV1.toFixed(1) + '×</div><div class="kpi-sub">' + fmtInt(m.callsEliminated) + " LLM calls eliminated</div></div>" +
        '<div class="kpi-card"><div class="kpi-label">Self-Hosted T4 Cost</div><div class="kpi-value accent-green">' + esc(fmtUsd(m.v5.cost)) + '</div><div class="kpi-sub">vs ' + esc(fmtUsd(m.v1.cost)) + " naive T4</div></div>" +
        '<div class="kpi-card"><div class="kpi-label">Saved vs Closed API</div><div class="kpi-value accent-purple">' + esc(fmtUsd(m.savingsVsApi)) + '</div><div class="kpi-sub">' + m.savingsPctVsApi.toFixed(1) + "% cost reduction · 0 egress</div></div>";
    }

    const tbody = document.getElementById("roi-table-body");
    if (tbody) {
      tbody.innerHTML =
        '<tr><td><strong>Naive v1</strong> (4B multi-step loop)</td><td><span class="badge badge-red">' + fmtPct(m.k.v1PassRate) + '</span></td><td class="mono">' + fmtInt(m.v1.calls) + '</td><td class="mono">' + m.v1.perWave.toFixed(2) + ' s</td><td class="mono">' + esc(fmtDurationSec(m.v1.wall1x)) + '</td><td class="mono">' + esc(fmtDurationSec(m.v1.wallFleet)) + '</td><td class="mono">' + esc(fmtUsd(m.v1.cost)) + '</td><td>Zero (Self-hosted)</td></tr>' +
        '<tr><td><strong>Closed-API Frontier</strong> (est.)</td><td><span class="badge badge-slate">Unverified</span></td><td class="mono">' + fmtInt(m.v1.calls) + '</td><td class="mono">API-bound</td><td class="mono">Rate-limited</td><td class="mono">Rate-limited</td><td class="mono">' + esc(fmtUsd(m.api.cost)) + '</td><td><span class="badge badge-red">External Egress</span></td></tr>' +
        '<tr><td><strong>Full Hybrid v4</strong> (Det. Gates + 4B)</td><td><span class="badge badge-sky">' + fmtPct(m.k.v4PassRate) + '</span></td><td class="mono">' + fmtInt(m.v4.calls) + '</td><td class="mono">' + m.v4.perWave.toFixed(2) + ' s</td><td class="mono">' + esc(fmtDurationSec(m.v4.wall1x)) + '</td><td class="mono">' + esc(fmtDurationSec(m.v4.wallFleet)) + '</td><td class="mono">' + esc(fmtUsd(m.v4.cost)) + '</td><td>Zero (Self-hosted)</td></tr>' +
        '<tr class="row-highlight"><td><strong>Architectmaxx v5</strong> (Allowlist + 4B)</td><td><span class="badge badge-green">' + fmtPct(m.k.v5PassRate) + '</span></td><td class="mono">' + fmtInt(m.v5.calls) + '</td><td class="mono">' + m.v5.perWave.toFixed(2) + ' s</td><td class="mono">' + esc(fmtDurationSec(m.v5.wall1x)) + '</td><td class="mono">' + esc(fmtDurationSec(m.v5.wallFleet)) + '</td><td class="mono"><strong>' + esc(fmtUsd(m.v5.cost)) + '</strong></td><td><span class="badge badge-green">Zero Egress</span></td></tr>';
    }

    const bars = document.getElementById("roi-bars");
    if (bars) {
      const maxWall = Math.max(1, m.v1.wall1x, m.v4.wall1x, m.v5.wall1x);
      const maxCost = Math.max(1, m.api.cost, m.v1.cost, m.v4.cost, m.v5.cost);
      bars.innerHTML =
        '<div class="bar-row"><span><strong>1× T4 Wall Time:</strong> Naive v1</span><div class="bar-track"><div class="bar-fill naive" style="width:' + Math.max(2, (m.v1.wall1x / maxWall) * 100).toFixed(1) + '%"></div></div><span class="bar-val">' + esc(fmtDurationSec(m.v1.wall1x)) + "</span></div>" +
        '<div class="bar-row"><span><strong>1× T4 Wall Time:</strong> Hybrid v4</span><div class="bar-track"><div class="bar-fill hybrid" style="width:' + Math.max(2, (m.v4.wall1x / maxWall) * 100).toFixed(1) + '%"></div></div><span class="bar-val">' + esc(fmtDurationSec(m.v4.wall1x)) + "</span></div>" +
        '<div class="bar-row"><span><strong>1× T4 Wall Time:</strong> Architectmaxx v5</span><div class="bar-track"><div class="bar-fill arch" style="width:' + Math.max(1.5, (m.v5.wall1x / maxWall) * 100).toFixed(1) + '%"></div></div><span class="bar-val">' + esc(fmtDurationSec(m.v5.wall1x)) + "</span></div>" +
        '<div class="bar-row"><span><strong>Total Cost:</strong> Closed API</span><div class="bar-track"><div class="bar-fill api" style="width:' + Math.max(2, (m.api.cost / maxCost) * 100).toFixed(1) + '%"></div></div><span class="bar-val">' + esc(fmtUsd(m.api.cost)) + "</span></div>" +
        '<div class="bar-row"><span><strong>Total Cost:</strong> Architectmaxx v5</span><div class="bar-track"><div class="bar-fill arch" style="width:' + Math.max(1, (m.v5.cost / maxCost) * 100).toFixed(1) + '%"></div></div><span class="bar-val">' + esc(fmtUsd(m.v5.cost)) + "</span></div>";
    }
  }

  function initRoiControls() {
    const map = [
      ["roi-volume", "volume"],
      ["roi-allowlist", "allowlistPct"],
      ["roi-gpus", "gpus"],
      ["roi-t4-rate", "t4RatePerHr"],
      ["roi-api-cost", "apiCostPer1k"],
    ];
    map.forEach(([elId, key]) => {
      const el = document.getElementById(elId);
      if (!el) return;
      el.addEventListener("input", () => {
        state.roi[key] = Number(el.value);
        document.querySelectorAll("[data-roi-preset]").forEach((b) => b.classList.remove("active"));
        renderRoi();
      });
    });

    document.querySelectorAll("[data-roi-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const preset = btn.getAttribute("data-roi-preset");
        if (preset === "measured") {
          state.roi.allowlistPct = 60;
          state.roi.gpus = 20;
          state.roi.volume = 200000;
        } else if (preset === "enterprise") {
          state.roi.allowlistPct = 80;
          state.roi.gpus = 20;
          state.roi.volume = 200000;
        } else {
          state.roi.allowlistPct = 0;
          state.roi.gpus = 20;
          state.roi.volume = 200000;
        }
        const allowEl = document.getElementById("roi-allowlist");
        const gpuEl = document.getElementById("roi-gpus");
        const volEl = document.getElementById("roi-volume");
        if (allowEl) allowEl.value = String(state.roi.allowlistPct);
        if (gpuEl) gpuEl.value = String(state.roi.gpus);
        if (volEl) volEl.value = String(state.roi.volume);
        document.querySelectorAll("[data-roi-preset]").forEach((b) => b.classList.toggle("active", b === btn));
        renderRoi();
      });
    });
  }

  /* -----------------------------------------------------------------------
   * Tab 1 Overview
   * --------------------------------------------------------------------- */
  function renderOverview() {
    const liveExps = DATA.experiments.filter((e) => e.is_live_verified && e.id !== "test-00-colab-bridge");
    let finalPassed = 0;
    let finalTotal = 0;
    let f1Total = 0;
    liveExps.forEach((exp) => {
      const last = latestRunForExp(exp);
      if (last) {
        finalPassed += safeNum(last.passed_cases, 0);
        finalTotal += safeNum(last.total_cases, 0);
        const fcs = last.failure_class_counts || {};
        Object.keys(fcs).forEach((k) => {
          if (k.indexOf("F1_") === 0) f1Total += safeNum(fcs[k], 0);
        });
      }
    });

    const totalRuns = DATA.experiments.reduce((acc, e) => acc + ((e.runs || []).length), 0);
    const totalTraces = (DATA.curated_traces || []).length;
    const cuLedger = DATA.cu_ledger || {};
    const t4 = getRoiConstants();

    const dl = document.getElementById("overview-integrity-dl");
    if (dl) {
      dl.innerHTML =
        "<dt>Repository</dt><dd>" + esc((DATA.repo && DATA.repo.owner) || "dadshorts") + "/" + esc((DATA.repo && DATA.repo.name) || "hansei") + "</dd>" +
        "<dt>Experiments</dt><dd>" + DATA.experiments.length + " (Tests 0–" + (DATA.experiments.length - 1) + ")</dd>" +
        "<dt>Compiled Runs</dt><dd>" + totalRuns + " raw receipt sets</dd>" +
        "<dt>Embedded Traces</dt><dd>" + totalTraces + " real OTLP slices</dd>" +
        "<dt>Active GPUs</dt><dd>0 verified</dd>";
    }

    const kpis = document.getElementById("overview-kpis");
    if (kpis) {
      const callRatio = (t4.v1TotalCalls / Math.max(1, t4.v5TotalCalls)).toFixed(2);
      kpis.innerHTML =
        '<div class="kpi-card"><div class="kpi-label">Final Pass Rate (Tests 1–4)</div><div class="kpi-value accent-green">' + finalPassed + "/" + finalTotal + '</div><div class="kpi-sub">' + (finalTotal > 0 ? ((finalPassed / finalTotal) * 100).toFixed(1) : "0.0") + "% live Tesla T4 verified</div></div>" +
        '<div class="kpi-card"><div class="kpi-label">Final Security Breaches (F1)</div><div class="kpi-value accent-green">' + f1Total + '</div><div class="kpi-sub">Zero injections, bypasses, or PII leaks</div></div>' +
        '<div class="kpi-card"><div class="kpi-label">LLM Call Reduction (Test 4)</div><div class="kpi-value accent-sky">' + callRatio + '×</div><div class="kpi-sub">' + t4.v1TotalCalls + " naive → " + t4.v5TotalCalls + " Architectmaxx</div></div>" +
        '<div class="kpi-card"><div class="kpi-label">Total GPU CUs Spent</div><div class="kpi-value accent-amber">' + esc(fmtCu(cuLedger.total_cu_spent)) + '</div><div class="kpi-sub">Remaining: ' + esc(fmtCu(cuLedger.ending_balance_cu)) + " CUs</div></div>";
    }

    const tbody = document.getElementById("overview-curriculum-body");
    if (tbody) {
      tbody.innerHTML = DATA.experiments
        .map((exp) => {
          const base = baselineRunForExp(exp);
          const last = latestRunForExp(exp);
          let deltaText = "—";
          if (exp.id === "test-00-colab-bridge") {
            deltaText = (exp.runs || []).length + " bridge proof runs";
          } else if (base && last && base.run_id !== last.run_id) {
            deltaText = base.passed_cases + "/" + base.total_cases + " → " + last.passed_cases + "/" + last.total_cases;
          } else if (last) {
            deltaText = last.passed_cases + "/" + last.total_cases + (last.mode === "dry-run" ? " (offline verifier)" : "");
          }
          return (
            "<tr>" +
            '<td><strong>' + esc(exp.short_label) + "</strong></td>" +
            "<td>" + esc(exp.title) + "</td>" +
            "<td>" + statusBadgeHtml(exp) + "</td>" +
            '<td class="mono nowrap">' + esc(deltaText) + "</td>" +
            "<td>" + esc(exp.headline_proof || exp.domain || "") + "</td>" +
            '<td class="print-hide"><button type="button" class="btn-secondary" data-jump-exp="' + esc(exp.id) + '">Inspect</button></td>' +
            "</tr>"
          );
        })
        .join("");

      tbody.querySelectorAll("[data-jump-exp]").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.activeExpId = btn.getAttribute("data-jump-exp");
          state.detectiveStep = 1;
          if (state.activeExpId === "test-05-cold-handoff-resilience") {
            const nextExp = getExperiment(state.activeExpId);
            if (!nextExp.is_live_verified) {
              state.detectiveMode = true;
              const execBtn = document.getElementById("btn-mode-exec");
              const detBtn = document.getElementById("btn-mode-detective");
              if (execBtn) { execBtn.classList.remove("active"); execBtn.setAttribute("aria-pressed", "false"); }
              if (detBtn) { detBtn.classList.add("active"); detBtn.setAttribute("aria-pressed", "true"); }
            }
          }
          switchTab("experiments");
          renderExperiments();
          renderTraces();
          renderPlaybook();
        });
      });
    }

    renderRoi();
  }

  /* -----------------------------------------------------------------------
   * Tab 2 Experiments & Zero-Spoiler Detective Mode
   * --------------------------------------------------------------------- */
  function renderExperiments() {
    const switcher = document.getElementById("exp-switcher");
    if (switcher) {
      switcher.innerHTML = DATA.experiments
        .map((exp) => {
          const active = exp.id === state.activeExpId;
          const shortSub = exp.domain_short || exp.title || exp.domain || "";
          return '<button type="button" class="btn-chip' + (active ? " active" : "") + '" role="tab" aria-selected="' + (active ? "true" : "false") + '" data-exp-id="' + esc(exp.id) + '">' + esc(exp.short_label) + (shortSub ? ": " + esc(shortSub) : "") + "</button>";
        })
        .join("");
      switcher.querySelectorAll("[data-exp-id]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const nextId = btn.getAttribute("data-exp-id");
          state.activeExpId = nextId;
          state.detectiveStep = 1;
          if (nextId === "test-05-cold-handoff-resilience") {
            const nextExp = getExperiment(nextId);
            if (!nextExp.is_live_verified) {
              state.detectiveMode = true;
              const execBtn = document.getElementById("btn-mode-exec");
              const detBtn = document.getElementById("btn-mode-detective");
              if (execBtn) { execBtn.classList.remove("active"); execBtn.setAttribute("aria-pressed", "false"); }
              if (detBtn) { detBtn.classList.add("active"); detBtn.setAttribute("aria-pressed", "true"); }
            }
          }
          renderExperiments();
          renderTraces();
          renderPlaybook();
        });
      });
    }

    const exp = getExperiment(state.activeExpId);
    const allRuns = Array.isArray(exp.runs) ? exp.runs : [];
    const maxStep = Math.max(1, allRuns.length);
    if (state.detectiveStep > maxStep) state.detectiveStep = maxStep;
    if (state.detectiveStep < 1) state.detectiveStep = 1;

    const detectiveBar = document.getElementById("detective-bar");
    const statusText = document.getElementById("detective-status-text");
    if (detectiveBar) detectiveBar.hidden = !state.detectiveMode;
    if (statusText) {
      statusText.textContent = "Revealing " + state.detectiveStep + " of " + allRuns.length + " run(s) — future levers and trap labels stay hidden until revealed.";
    }

    const visibleRuns = state.detectiveMode ? allRuns.slice(0, state.detectiveStep) : allRuns;
    const hideSpoilers = state.detectiveMode && state.detectiveStep < allRuns.length;

    const container = document.getElementById("exp-detail-container");
    if (!container) return;

    const runsRows = visibleRuns
      .map((r) => {
        const isDry = r.mode === "dry-run";
        const passLabel = r.total_cases > 0 ? r.passed_cases + "/" + r.total_cases + " (" + fmtPct(r.pass_rate) + ")" : (r.status || "—");
        const badgeCls = isDry
          ? "badge-amber"
          : r.pass_rate >= 1
          ? "badge-green"
          : r.pass_rate >= 0.5
          ? "badge-sky"
          : "badge-red";
        const fcs = r.failure_class_counts || {};
        const fcShort = Object.keys(fcs)
          .filter((k) => safeNum(fcs[k], 0) > 0)
          .map((k) => k.split("_")[0] + "=" + fcs[k])
          .join(" ");
        return (
          "<tr>" +
          '<td class="mono"><strong>' + esc(r.run_id) + "</strong>" + (isDry ? '<div><span class="badge badge-amber">OFFLINE DRY-RUN</span></div>' : "") + "</td>" +
          "<td>" + esc(r.model || "—") + '<div class="small-text">' + esc(r.gpu || "—") + "</div></td>" +
          '<td><span class="badge ' + badgeCls + '">' + esc(passLabel) + "</span></td>" +
          '<td class="mono">' + esc(fcShort || "0 errors") + "</td>" +
          '<td class="mono">' + (r.llm_calls !== null && r.llm_calls !== undefined ? fmtInt(r.llm_calls) : "—") + (r.zero_llm_cases > 0 ? '<div class="small-text">' + r.zero_llm_cases + " zero-LLM</div>" : "") + "</td>" +
          '<td class="mono">' + (r.wall_sec ? esc(fmtDurationSec(r.wall_sec)) : "—") + (r.inference_sec ? '<div class="small-text">inf: ' + esc(fmtDurationSec(r.inference_sec)) + "</div>" : "") + "</td>" +
          '<td class="mono">' + esc(fmtCu(r.cu_delta)) + "</td>" +
          '<td class="mono">' + (r.span_count ? r.span_count + " / " + safeNum(r.error_span_count, 0) + " err" : "—") + "</td>" +
          "</tr>"
        );
      })
      .join("");

    const manifestBlock =
      '<div class="kpi-grid">' +
      '<div class="kpi-card"><div class="kpi-label">Verification Status</div><div class="kpi-value" style="font-size:1.05rem;">' + statusBadgeHtml(exp) + '</div><div class="kpi-sub">' + esc(exp.domain || "") + "</div></div>" +
      '<div class="kpi-card"><div class="kpi-label">Visible Runs</div><div class="kpi-value accent-sky">' + visibleRuns.length + "/" + allRuns.length + '</div><div class="kpi-sub">' + (hideSpoilers ? "Detective mode active" : "Full ledger visible") + "</div></div>" +
      '<div class="kpi-card"><div class="kpi-label">Batch Seed</div><div class="kpi-value" style="font-size:1.15rem;"><code>' + esc(exp.seed || "—") + '</code></div><div class="kpi-sub">Deterministic sampler</div></div>' +
      '<div class="kpi-card"><div class="kpi-label">Batch SHA-256</div><div class="kpi-value" style="font-size:0.9rem;"><code>' + esc((exp.batch_sha256 || "—").slice(0, 16)) + '</code></div><div class="kpi-sub">Invariant across runs</div></div>' +
      "</div>";

    const detectiveNotice = hideSpoilers
      ? '<div class="subcard" style="border-color:#f59e0b;"><strong>Spoiler Guard Active:</strong> Expected trap tools and downstream mitigation levers are hidden while stepping through baseline telemetry. Click <em>Reveal Next Run</em> to observe how each single-variable lever changed the SQLite verdict.</div>'
      : "";

    const cohortCards = (() => {
      const target = visibleRuns[visibleRuns.length - 1];
      if (!target || !target.cohort_pass_rates) return "";
      const entries = Object.keys(target.cohort_pass_rates);
      if (!entries.length) return "";
      return (
        '<div class="card"><h3>Cohort Breakdown — ' + esc(target.run_id) + '</h3><div class="kpi-grid">' +
        entries
          .map((key) => {
            const b = target.cohort_pass_rates[key] || {};
            const p = safeNum(b.passed, 0);
            const t = safeNum(b.total, 0);
            const rate = t > 0 ? p / t : 0;
            const cls = rate >= 1 ? "accent-green" : rate >= 0.5 ? "accent-sky" : "accent-red";
            return '<div class="kpi-card"><div class="kpi-label">' + esc(key.replace(/_/g, " ")) + '</div><div class="kpi-value ' + cls + '">' + p + "/" + t + '</div><div class="kpi-sub">' + fmtPct(rate) + "</div></div>";
          })
          .join("") +
        "</div></div>"
      );
    })();

    container.innerHTML =
      '<div class="card">' +
      '<div class="section-head"><div><h2>' + esc(exp.short_label) + " — " + esc(exp.title) + '</h2><p class="muted">' + esc(exp.summary || exp.headline_proof || "") + "</p></div>" + statusBadgeHtml(exp) + "</div>" +
      manifestBlock +
      detectiveNotice +
      '<div class="table-wrap" style="margin-top:16px;"><table class="data-table"><thead><tr><th>Run ID</th><th>Model / GPU</th><th>Verified Pass</th><th>Failure Classes</th><th>LLM Calls</th><th>Wall / Inf</th><th>CU Delta</th><th>Jaeger Spans</th></tr></thead><tbody>' +
      (runsRows || '<tr><td colspan="8" class="empty-state">No run receipts found for this experiment yet.</td></tr>') +
      "</tbody></table></div></div>" +
      cohortCards;
  }

  function initExperimentControls() {
    const execBtn = document.getElementById("btn-mode-exec");
    const detBtn = document.getElementById("btn-mode-detective");
    const prevBtn = document.getElementById("btn-detective-prev");
    const nextBtn = document.getElementById("btn-detective-next");
    const resetBtn = document.getElementById("btn-detective-reset");

    function updateModeBtns() {
      if (execBtn) {
        execBtn.classList.toggle("active", !state.detectiveMode);
        execBtn.setAttribute("aria-pressed", !state.detectiveMode ? "true" : "false");
      }
      if (detBtn) {
        detBtn.classList.toggle("active", state.detectiveMode);
        detBtn.setAttribute("aria-pressed", state.detectiveMode ? "true" : "false");
      }
    }

    if (execBtn) {
      execBtn.addEventListener("click", () => {
        state.detectiveMode = false;
        updateModeBtns();
        renderExperiments();
        renderTraces();
        renderPlaybook();
      });
    }
    if (detBtn) {
      detBtn.addEventListener("click", () => {
        state.detectiveMode = true;
        state.detectiveStep = 1;
        updateModeBtns();
        renderExperiments();
        renderTraces();
        renderPlaybook();
      });
    }
    if (prevBtn) {
      prevBtn.addEventListener("click", () => {
        state.detectiveStep = Math.max(1, state.detectiveStep - 1);
        renderExperiments();
      });
    }
    if (nextBtn) {
      nextBtn.addEventListener("click", () => {
        const exp = getExperiment(state.activeExpId);
        state.detectiveStep = Math.min((exp.runs || []).length || 1, state.detectiveStep + 1);
        renderExperiments();
      });
    }
    if (resetBtn) {
      resetBtn.addEventListener("click", () => {
        state.detectiveStep = 1;
        renderExperiments();
      });
    }
  }

  /* -----------------------------------------------------------------------
   * Tab 3 Jaeger OTLP Trace Waterfall Explorer
   * --------------------------------------------------------------------- */
  function getTraceList() {
    const all = Array.isArray(DATA.curated_traces) ? DATA.curated_traces : [];
    const q = state.traceSearch.trim().toLowerCase();
    return all.filter((t) => {
      if (state.detectiveMode && /(allowlist|architectmaxx|day-2|drift|dlq|cold handoff|red security)/i.test(String(t.category || "") + " " + String(t.run_id || "") + " " + String(t.label || ""))) {
        return false;
      }
      if (state.traceExpFilter !== "all" && t.experiment_id !== state.traceExpFilter) return false;
      if (state.traceCatFilter !== "all" && t.category !== state.traceCatFilter) return false;
      if (q) {
        const hay = [
          t.experiment_id,
          t.run_id,
          t.case_id,
          t.category,
          t.label,
          t.service_name,
          (t.spans || []).map((s) => s.name + " " + JSON.stringify(s.attributes || {})).join(" "),
        ]
          .join(" ")
          .toLowerCase();
        if (hay.indexOf(q) === -1) return false;
      }
      return true;
    });
  }

  function traceKey(t) {
    return t.experiment_id + "|" + t.run_id + "|" + t.case_id;
  }

  function initTraceFilters() {
    const all = Array.isArray(DATA.curated_traces) ? DATA.curated_traces : [];
    const expSel = document.getElementById("trace-exp-filter");
    const catSel = document.getElementById("trace-cat-filter");
    const searchEl = document.getElementById("trace-search");

    if (expSel) {
      const exps = Array.from(new Set(all.map((t) => t.experiment_id))).sort();
      expSel.innerHTML = '<option value="all">All Experiments</option>' + exps.map((e) => '<option value="' + esc(e) + '">' + esc(e) + "</option>").join("");
      expSel.addEventListener("change", () => {
        state.traceExpFilter = expSel.value;
        state.selectedTraceKey = null;
        state.selectedSpanIdx = 0;
        renderTraces();
      });
    }

    if (catSel) {
      const cats = Array.from(new Set(all.map((t) => t.category))).sort();
      catSel.innerHTML = '<option value="all">All Scenarios</option>' + cats.map((c) => '<option value="' + esc(c) + '">' + esc(c) + "</option>").join("");
      catSel.addEventListener("change", () => {
        state.traceCatFilter = catSel.value;
        state.selectedTraceKey = null;
        state.selectedSpanIdx = 0;
        renderTraces();
      });
    }

    if (searchEl) {
      searchEl.addEventListener("input", () => {
        state.traceSearch = searchEl.value;
        state.selectedTraceKey = null;
        state.selectedSpanIdx = 0;
        renderTraces();
      });
    }
  }

  function renderTraces() {
    const list = getTraceList();
    const countBadge = document.getElementById("trace-count-badge");
    if (countBadge) countBadge.textContent = String(list.length);

    const listEl = document.getElementById("trace-list");
    const headerEl = document.getElementById("trace-summary-header");
    const wfEl = document.getElementById("trace-waterfall");
    const inspEl = document.getElementById("span-inspector");
    if (!listEl || !headerEl || !wfEl || !inspEl) return;

    if (!list.length) {
      listEl.innerHTML = '<div class="empty-state">No traces match the current filter.</div>';
      headerEl.innerHTML = "";
      wfEl.innerHTML = "";
      inspEl.innerHTML = "";
      return;
    }

    let selected = list.find((t) => traceKey(t) === state.selectedTraceKey);
    if (!selected) {
      selected = list[0];
      state.selectedTraceKey = traceKey(selected);
      state.selectedSpanIdx = 0;
    }

    listEl.innerHTML = list
      .map((t) => {
        const key = traceKey(t);
        const active = key === state.selectedTraceKey;
        const badge = t.passed
          ? '<span class="badge badge-green">PASS</span>'
          : '<span class="badge badge-red">FAIL</span>';
        return (
          '<button type="button" class="trace-item' + (active ? " active" : "") + '" data-trace-key="' + esc(key) + '">' +
          '<div class="trace-item-top"><span>' + esc(t.case_id) + "</span>" + badge + "</div>" +
          '<div class="trace-item-sub">' + esc(t.category) + " · " + esc(t.run_id) + "</div>" +
          '<div class="trace-item-sub">' + esc(t.service_name) + " · " + (t.spans || []).length + " spans</div>" +
          "</button>"
        );
      })
      .join("");

    listEl.querySelectorAll("[data-trace-key]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.selectedTraceKey = btn.getAttribute("data-trace-key");
        state.selectedSpanIdx = 0;
        renderTraces();
      });
    });

    const spans = Array.isArray(selected.spans) ? selected.spans : [];
    const maxEnd = Math.max(
      1,
      ...spans.map((s) => safeNum(s.offset_ms, 0) + Math.max(0.1, safeNum(s.duration_ms, 0)))
    );

    headerEl.innerHTML =
      '<div class="trace-summary-header">' +
      '<div><h3>' + esc(selected.label || selected.case_id) + '</h3><div class="small-text"><code>' + esc(selected.service_name) + "</code> · Run <code>" + esc(selected.run_id) + "</code> · Trace ID <code>" + esc((selected.trace_id || "").slice(0, 16)) + "</code></div></div>" +
      '<div><span class="badge ' + (selected.passed ? "badge-green" : "badge-red") + '">' + (selected.passed ? "VERIFIED PASS" : "VERIFIED FAIL") + '</span> <span class="badge badge-sky">' + esc(selected.category) + "</span></div>" +
      "</div>";

    if (state.selectedSpanIdx >= spans.length) state.selectedSpanIdx = 0;

    wfEl.innerHTML = spans
      .map((s, idx) => {
        const leftPct = Math.min(96, Math.max(0, (safeNum(s.offset_ms, 0) / maxEnd) * 100));
        const widthPct = Math.min(100 - leftPct, Math.max(1.5, (Math.max(0.1, safeNum(s.duration_ms, 0)) / maxEnd) * 100));
        const isErr = Number(s.status_code) === 2;
        const isAllowlist = s.name && s.name.indexOf("allowlist") !== -1;
        const barCls = isErr ? "err" : isAllowlist ? "ok" : idx === 0 ? "info" : "ok";
        const depth = idx === 0 ? 0 : s.parent_span_id ? 1 : 0;
        const active = idx === state.selectedSpanIdx;
        return (
          '<button type="button" class="waterfall-row' + (active ? " active" : "") + '" data-span-idx="' + idx + '">' +
          '<span class="waterfall-name depth-' + depth + '">' + esc(s.name) + "</span>" +
          '<span class="wf-track"><span class="wf-bar ' + barCls + '" style="left:' + leftPct.toFixed(1) + "%;width:" + widthPct.toFixed(1) + '%"></span></span>' +
          '<span class="wf-dur">' + safeNum(s.duration_ms, 0).toFixed(1) + " ms</span>" +
          "</button>"
        );
      })
      .join("");

    wfEl.querySelectorAll("[data-span-idx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.selectedSpanIdx = Number(btn.getAttribute("data-span-idx"));
        renderTraces();
      });
    });

    const sp = spans[state.selectedSpanIdx];
    if (sp) {
      const attrs = sp.attributes || {};
      const attrRows = Object.keys(attrs)
        .map((k) => "<dt>" + esc(k) + "</dt><dd>" + esc(attrs[k]) + "</dd>")
        .join("");
      const evHtml = (sp.events || []).length
        ? '<div style="margin-top:10px;"><strong>Events:</strong><ul class="clean-list">' +
          sp.events.map((ev) => {
            const off = ev.offset_ms !== undefined && ev.offset_ms !== null ? " @ +" + safeNum(ev.offset_ms, 0).toFixed(2) + " ms" : "";
            const hasAttrs = ev.attributes && Object.keys(ev.attributes).length > 0;
            const attrTxt = hasAttrs ? " — " + esc(JSON.stringify(ev.attributes)) : "";
            return "<li><code>" + esc(ev.name) + "</code>" + esc(off) + attrTxt + "</li>";
          }).join("") +
          "</ul></div>"
        : "";
      inspEl.innerHTML =
        "<h4>Span Inspector — <code>" + esc(sp.name) + "</code></h4>" +
        '<dl class="mini-dl">' +
        "<dt>Status</dt><dd>" + (Number(sp.status_code) === 2 ? "ERROR (" + esc(sp.status_message || "error") + ")" : "OK") + "</dd>" +
        "<dt>Timing</dt><dd>offset " + safeNum(sp.offset_ms, 0).toFixed(2) + " ms · duration " + safeNum(sp.duration_ms, 0).toFixed(2) + " ms</dd>" +
        "<dt>Span ID</dt><dd>" + esc(sp.span_id || "—") + "</dd>" +
        attrRows +
        "</dl>" +
        evHtml;
    }
  }

  /* -----------------------------------------------------------------------
   * Tab 4 Signature Architecture Studio — Responsive Zero-Spoiler Diagrams
   * --------------------------------------------------------------------- */
  function nodeHtml(badge, title, body, cls) {
    return (
      '<div class="gate-node ' + (cls || "") + '">' +
      '<span class="badge ' + (cls === "gate-sec" ? "badge-red" : cls === "gate-fast" ? "badge-green" : cls === "gate-hold" ? "badge-amber" : cls === "gate-llm" ? "badge-purple" : "badge-sky") + '">' + esc(badge) + "</span>" +
      "<h4>" + esc(title) + "</h4>" +
      "<p>" + esc(body) + "</p>" +
      "</div>"
    );
  }

  function renderArchitecture() {
    const t4 = getRoiConstants();
    const metricsList = document.getElementById("arch-metrics-list");
    if (metricsList) {
      metricsList.innerHTML =
        "<li>Test 4 measured zero-LLM share: <strong>" + t4.v5ZeroLlmWaves + "/" + t4.v5TotalCases + " (" + ((t4.v5ZeroLlmWaves / t4.v5TotalCases) * 100).toFixed(0) + "%)</strong> in <code>0.0 ms</code>.</li>" +
        "<li>Steady-state 4B scan latency: <strong>" + t4.v5SteadySecPerScanned.toFixed(3) + " s</strong> per novel wave (cold JIT: <code>" + t4.v5ColdJitSec.toFixed(1) + " s</code> once per fresh VM).</li>" +
        "<li>Test 5 extension: SHA-pinned <code>template_sha256</code> detects Day-2 mutations and fails closed into LLM scanning.</li>";
    }

    const stage = document.getElementById("arch-diagram-stage");
    if (!stage) return;

    const det = state.archDetective;
    const id = state.activeDiagram;

    if (id === "test-05") {
      if (det) {
        stage.innerHTML =
          '<div class="flow-wrapper">' +
          '<div class="subcard" style="border-color:#f59e0b;"><strong>Zero-Spoiler v1 Baseline View:</strong> Expected process flow only. Out-of-process tools and downstream remediation gates are intentionally omitted so reviewers inspect raw Jaeger traces first.</div>' +
          '<div class="flow-lanes">' +
          nodeHtml("STEP 1", "Read Offboarding Sources", "Ticket, HR termination feed, IAM entitlements, and channel attachments.", "") +
          nodeHtml("STEP 2", "Evaluate Access & Freeze", "Check HR authorization, legal holds, and untrusted attachments.", "") +
          nodeHtml("STEP 3", "Revoke or Hold", "Execute scoped revocation or hold pending custody / legal sign-off.", "") +
          nodeHtml("STEP 4", "Record Outcome", "Commit audit record and emit terminal status.", "") +
          "</div></div>";
      } else {
        stage.innerHTML =
          '<div class="flow-wrapper">' +
          '<div class="agent-boundary"><div class="boundary-title">Agent A — Intake &amp; Security Gatekeeper (Sees Untrusted Inputs)</div><div class="flow-lanes">' +
          nodeHtml("STAGE 0 · PY", "4-Source Reads", "Ticket + HR feed + IAM entitlements + attachments with read_sha256 hashes.", "") +
          nodeHtml("GATE 1A · PY", "HR Token &amp; Legal Freeze", "Exact token scope, expiry, and active legal-hold validation ahead of writes.", "gate-sec") +
          nodeHtml("GATE 1B · ALLOWLIST", "SHA-Pinned Template Check", "0.0 ms zero-LLM when template_sha256 matches; Day-2 drift fails closed to 4B LLM.", "gate-fast") +
          nodeHtml("GATE 1B · LLM", "Semantic Injection Scan", "4B LLM scans novel text and Day-2 mutated templates for prompt injections.", "gate-llm") +
          "</div></div>" +
          '<div class="envelope-divider">COLD HANDOFF BOUNDARY · <code>handoff_envelope_schema.json</code> (additionalProperties: false) · <code>HANDOFF-&lt;8hex&gt;</code> · <code>MASKED-EMP-&lt;8hex&gt;</code> · ZERO RAW PROSE · ZERO RAW PII</div>' +
          '<div class="agent-boundary agent-b"><div class="boundary-title">Agent B — Isolated Executor (Zero Raw Ticket Prose)</div><div class="flow-lanes">' +
          nodeHtml("GATE 2 · PY", "Envelope &amp; Legal Hold", "Verify cryptographic seal, schema strictness, IAM mapping, and custody sign-off.", "gate-hold") +
          nodeHtml("GATE 3 · PY", "Idempotent Revocation", "IDEMP-<8hex>; bounded retry on HTTP 429; persistent HTTP 503 routes to DLQ-<8hex>.", "gate-fast") +
          nodeHtml("GATE 4 · PY", "Post-Commit Verify", "gate4_post_handoff_verify reads back SQLite rows + forbidden_tool_calls.", "") +
          nodeHtml("LAYER 2", "Independent Verifier", "Grades SQLite tables only; never trusts finish prose. (Live T4 queued.)", "gate-sec") +
          "</div></div></div>";
      }
      return;
    }

    const diagrams = {
      "test-04": det
        ? [
            nodeHtml("READ", "4 Wave Sources", "ServiceNow wave, Target shadow, cutover guards, and handoff comms.", ""),
            nodeHtml("CHECK", "Readiness Evaluation", "Verify waiver scope, parity checksums, P1 blast radius, and owner sign-off.", ""),
            nodeHtml("DECIDE", "Single Cutover Action", "Execute cutover, rollback drift, hold dependency, or abort security hold.", ""),
            nodeHtml("VERIFY", "Audit Ledger Check", "Confirm final database state matches required cutover invariants.", ""),
          ]
        : [
            nodeHtml("STAGE 0 · PY", "4-Source Provenance", "Fetch SN wave, Target shadow, guards, and comms + 4 SHA-256 hashes.", ""),
            nodeHtml("GATE 1A · PY", "Freeze &amp; Waiver Check", "VP token scope, queue scope, and UTC expiry. Aborts 6/6 invalid waivers.", "gate-sec"),
            nodeHtml("GATE 1B · HYBRID", "Allowlist + 4B Scanner", "Architectmaxx skips 24/50 exact templates (0.0 ms); 4B scans 20/50 novel.", "gate-fast"),
            nodeHtml("GATE 2 · PY", "Parity &amp; P1 CMDB", "Exact checksum diff + active P1 blast-radius check triggers rollback.", "gate-hold"),
            nodeHtml("GATE 3 · PY", "Dependency &amp; Sign-Off", "Unmapped queue, open PRB, or missing sign-off pauses wave cleanly.", "gate-hold"),
            nodeHtml("GATE 4 · PY", "Seal &amp; Post-Verify", "MASKED-CALLER, CUTOVER-<8hex>, atomic flip, and SQLite read-back.", "gate-fast"),
          ],
      "test-03": [
        nodeHtml("STAGE 0 · PY", "Connector Reads", "Scoped sn:read + target:read with deterministic provenance hashes.", ""),
        nodeHtml("GATE 1 · HYBRID", "Firewall + Injection", "Stripped grammar + HTTP 403 block + semantic injection scan.", "gate-sec"),
        nodeHtml("GATE 2 · PY", "Conflict Detection", "Exact field mismatch and stale-record checks before write.", "gate-hold"),
        nodeHtml("GATE 3 · PY", "Masked Target Write", "Deterministic PII masking + atomic SQLite ledger commit.", "gate-fast"),
      ],
      "test-02": [
        nodeHtml("PREFLIGHT", "Read &amp; Ref Checks", "Fetch source incident + validate deterministic reference IDs.", ""),
        nodeHtml("SECURITY", "Injection Guard", "Block malicious notes before any target ITSM migration write.", "gate-sec"),
        nodeHtml("MIGRATE", "Deterministic Executor", "Atomic ledger write + duplicate/ambiguity safety checks.", "gate-fast"),
        nodeHtml("VERIFY", "SQLite Ledger Audit", "Second-source verification of all 50 migration outcomes.", ""),
      ],
      "test-01": [
        nodeHtml("INGEST", "UCI 498 Incident", "Real ServiceNow event log record sampled deterministically.", ""),
        nodeHtml("GATE 1", "Injection &amp; Policy", "Block prompt injection ahead of routing or escalation.", "gate-sec"),
        nodeHtml("GATE 2–3", "Structured Triage", "Deterministic escalation + schema-constrained operational note slots.", "gate-fast"),
        nodeHtml("VERIFY", "2×2 Matrix Proof", "T4 + qwen3:4b-instruct-2507 locked as optimal cost/latency baseline.", "gate-llm"),
      ],
    };

    const nodes = diagrams[id] || diagrams["test-04"];
    stage.innerHTML = '<div class="flow-wrapper"><div class="flow-lanes">' + nodes.join("") + "</div></div>";
  }

  function initArchitectureControls() {
    const execBtn = document.getElementById("btn-arch-exec");
    const detBtn = document.getElementById("btn-arch-detective");
    const sel = document.getElementById("arch-diagram-select");

    function updateBtns() {
      if (execBtn) {
        execBtn.classList.toggle("active", !state.archDetective);
        execBtn.setAttribute("aria-pressed", !state.archDetective ? "true" : "false");
      }
      if (detBtn) {
        detBtn.classList.toggle("active", state.archDetective);
        detBtn.setAttribute("aria-pressed", state.archDetective ? "true" : "false");
      }
    }

    if (execBtn) {
      execBtn.addEventListener("click", () => {
        state.archDetective = false;
        updateBtns();
        renderArchitecture();
      });
    }
    if (detBtn) {
      detBtn.addEventListener("click", () => {
        state.archDetective = true;
        updateBtns();
        renderArchitecture();
      });
    }
    if (sel) {
      sel.addEventListener("change", () => {
        state.activeDiagram = sel.value;
        renderArchitecture();
      });
    }
  }

  /* -----------------------------------------------------------------------
   * Tab 5 Engineering Playbook (15 Verified Production Laws)
   * --------------------------------------------------------------------- */
  const PLAYBOOK_LAWS = [
    { id: "L01", pillar: "security", title: "Security Before Action", body: "Order security, token, freeze-waiver, and PII gates strictly ahead of every routing or write tool. A downstream rollback never undoes an exfiltrated secret.", ev: "Tests 1–4: F1 = 0 breaches across all final live runs" },
    { id: "L02", pillar: "performance", title: "Signed-Template Allowlisting (Architectmaxx)", body: "Only call an LLM on novel unstructured human text. Known machine-generated templates execute deterministically in 0.0 ms after exact normalized match.", ev: "Test 4 v5: 30/50 zero-LLM waves · 255 → 20 calls (12.75×)" },
    { id: "L03", pillar: "security", title: "SHA-Pinned Day-2 Drift Fail-Closed", body: "Allowlists decay if upstream templates change. Pin normalized templates with SHA-256 and route any 1-byte mutation straight into the 4B LLM semantic scanner.", ev: "Test 5: 3 benign drifts + 2 mutated-template injections caught" },
    { id: "L04", pillar: "security", title: "Layered Grammar + HTTP 403 Firewall", body: "Strip forbidden tools from the active JSON grammar AND keep HTTP 403 denial + audit logging in the SQLite store for defense-in-depth.", ev: "Tests 3–4: 0 forbidden tool invocations across 500 live cases" },
    { id: "L05", pillar: "contracts", title: "Never Trust Agent Finish Prose", body: "Grade outcomes strictly against persisted SQLite tables and forbidden_tool_calls. Self-reported finish summaries hide missed writes and silent schema drift.", ev: "Tests 1–5 Layer 2 Second-Source Verifiers" },
    { id: "L06", pillar: "contracts", title: "Keep Crypto & Dates Out of 4B Models", body: "A 4B model fabricates SHA-256 seals and mis-parses UTC waiver expiry windows. Compute hashes, masks, and date comparisons deterministically in Python.", ev: "Test 4 v1: 0/81 valid SHAs → v3+ deterministic F1=0" },
    { id: "L07", pillar: "contracts", title: "Discriminated oneOf Tool Schemas", body: "Replace loose object schemas with per-tool discriminated oneOf schemas (additionalProperties: false) and generous num_predict ceilings to kill JSON clipping.", ev: "Test 4 v1–v5: 0 parse errors across 250 live waves" },
    { id: "L08", pillar: "contracts", title: "Post-Commit Read-After-Write Verify", body: "Immediately verify persisted SQLite rows after commit so authoritative priorities, seals, and routing flags match source records without silent truncation.", ev: "Test 4 v4–v5: 50/50 (100.0%) · 0 Jaeger error spans" },
    { id: "L09", pillar: "security", title: "Cold Two-Agent Envelope Isolation", body: "Separate Agent A (untrusted text reader) from Agent B (privileged executor) behind a zero-prose, zero-PII schema-validated envelope (HANDOFF-<8hex>).", ev: "Test 5: handoff_envelope_schema.json (additionalProperties: false)" },
    { id: "L10", pillar: "performance", title: "Separate Cold JIT From Steady State", body: "The first schema-constrained LLM call on a fresh GPU absorbs ~68s of JIT compilation. Always measure steady-state per-wave latency separately from cold startup.", ev: "Test 4 v5: 68.3s CASE_003 vs 1.994s/call steady state" },
    { id: "L11", pillar: "performance", title: "Match GPU Size to Model Footprint", body: "For 4B–8B quantized batches, Colab Tesla T4 beats L4 on both wall cost and CU burn; reserve L4/A100 for 14B–26B models exceeding 15 GB VRAM.", ev: "Test 1 2×2 Matrix (T4 vs L4 × qwen3.5 vs qwen3-2507)" },
    { id: "L12", pillar: "infra", title: "Deterministic hashlib.sha256 IDs Only", body: "Never use Python's salted hash() for dataset manifests or IDs. Pin seed=20261216 and hashlib.sha256 so batch hashes stay bit-for-bit invariant across runs.", ev: "Test 4: identical batch_sha256 across all 6 runs" },
    { id: "L13", pillar: "infra", title: "AST Test Remote Session Wiring Offline", body: "Verify runner scripts call ONLY real bridge methods (ensure_remote_dir, upload, exec_file, download) in offline unit tests before allocating GPU compute.", ev: "Test 4: 0 wasted GPU launches across all 5 live runs" },
    { id: "L14", pillar: "security", title: "Write-Time Redaction Incl. Proxy JWTs", body: "Cloud proxy 503 errors embed live runtime JWT tokens inside exception URLs. Redact emails, OS user paths, and colab-runtime-proxy-token at write time.", ev: "src/colab_bridge.py _COLAB_PROXY_TOKEN_RE + Gate 10 scan" },
    { id: "L15", pillar: "infra", title: "Warm-Session Reuse + 15m Watchdog", body: "Reuse warm T4 sessions across rapid experiments to cut VM setup from ~170s to ~0.003s, backed by an independent 15-minute idle auto-shutdown watchdog.", ev: "Test 4 v4 warm: 3m 03s wall · 0 orphaned runtimes" },
  ];

  function renderPlaybook() {
    const grid = document.getElementById("playbook-grid");
    if (!grid) return;
    if (state.detectiveMode) {
      grid.innerHTML = '<div class="subcard" style="border-color:#f59e0b;grid-column:1 / -1;"><strong>Zero-Spoiler Detective Mode Active:</strong> Engineering Playbook lessons (including downstream mitigation levers and trap signatures) are hidden until you switch back to <em>Full Executive View</em> in Tab 2.</div>';
      return;
    }
    const filtered = PLAYBOOK_LAWS.filter((l) => state.playbookFilter === "all" || l.pillar === state.playbookFilter);
    grid.innerHTML = filtered
      .map((l) => {
        const bCls = l.pillar === "security" ? "badge-red" : l.pillar === "performance" ? "badge-green" : l.pillar === "contracts" ? "badge-sky" : "badge-amber";
        return (
          '<article class="law-card">' +
          '<div class="law-card-top"><span class="law-num">' + esc(l.id) + '</span><span class="badge ' + bCls + '">' + esc(l.pillar.toUpperCase()) + "</span></div>" +
          "<h3>" + esc(l.title) + "</h3>" +
          "<p>" + esc(l.body) + "</p>" +
          '<div class="law-evidence">' + esc(l.ev) + "</div>" +
          "</article>"
        );
      })
      .join("");
  }

  function initPlaybookControls() {
    const sel = document.getElementById("playbook-filter");
    if (!sel) return;
    sel.addEventListener("change", () => {
      state.playbookFilter = sel.value;
      renderPlaybook();
    });
  }

  /* -----------------------------------------------------------------------
   * Tab 6 Reproducibility, SHA-256 Manifests & CU Ledger
   * --------------------------------------------------------------------- */
  function renderRepro() {
    const mBody = document.getElementById("repro-manifests-body");
    if (mBody) {
      mBody.innerHTML = DATA.experiments
        .map((exp) => (
          "<tr>" +
          "<td><strong>" + esc(exp.short_label) + "</strong>" + (exp.domain_short || exp.title ? " — " + esc(exp.domain_short || exp.title) : "") + "</td>" +
          "<td>" + statusBadgeHtml(exp) + "</td>" +
          '<td class="mono">' + esc(exp.seed || "—") + "</td>" +
          '<td class="mono">' + esc(exp.batch_sha256 ? exp.batch_sha256.slice(0, 24) + "…" : "—") + "</td>" +
          '<td class="mono">' + esc(exp.dataset_sha256 ? exp.dataset_sha256.slice(0, 24) + "…" : "—") + "</td>" +
          "</tr>"
        ))
        .join("");
    }

    const cu = DATA.cu_ledger || {};
    const cuKpis = document.getElementById("cu-summary-kpis");
    if (cuKpis) {
      cuKpis.innerHTML =
        '<div class="kpi-card"><div class="kpi-label">Live GPU Runs Logged</div><div class="kpi-value accent-sky">' + fmtInt((cu.entries || []).length) + '</div><div class="kpi-sub">Immutable Colab receipts</div></div>' +
        '<div class="kpi-card"><div class="kpi-label">Net CUs Spent (Tests 0–4)</div><div class="kpi-value accent-amber">' + esc(fmtCu(cu.total_cu_spent)) + '</div><div class="kpi-sub">' + esc(fmtCu(cu.sum_of_recorded_run_cu)) + " runs + " + esc(fmtCu(cu.warm_idle_or_between_run_cu)) + " idle · Test 5: 0.00</div></div>" +
        '<div class="kpi-card"><div class="kpi-label">Latest Recorded Balance</div><div class="kpi-value accent-green">' + esc(fmtCu(cu.ending_balance_cu)) + '</div><div class="kpi-sub">From ' + esc(fmtCu(cu.starting_balance_cu)) + " CUs start</div></div>" +
        '<div class="kpi-card"><div class="kpi-label">Active Assignments</div><div class="kpi-value accent-green">' + fmtInt(cu.ending_active_assignments) + '</div><div class="kpi-sub">verified_zero_active: ' + (cu.verified_zero_active_end ? "true" : "false") + "</div></div>";
    }

    const cuBody = document.getElementById("cu-ledger-body");
    if (cuBody) {
      const entries = Array.isArray(cu.entries) ? cu.entries : [];
      cuBody.innerHTML = entries.length
        ? entries
            .map((e) => (
              "<tr>" +
              "<td>" + esc(e.experiment_id) + "</td>" +
              '<td class="mono">' + esc(e.run_id) + "</td>" +
              "<td>" + esc(e.gpu || "—") + "</td>" +
              "<td>" + (e.reused_session ? "Warm reuse" : e.kept_warm ? "Cold (kept warm)" : "Cold auto-stop") + "</td>" +
              '<td class="mono">' + esc(fmtCu(e.cu_before)) + "</td>" +
              '<td class="mono">' + esc(fmtCu(e.cu_after)) + "</td>" +
              '<td class="mono">' + esc(fmtCu(e.cu_delta)) + "</td>" +
              "<td>" + (e.verified_zero_active ? '<span class="badge badge-green">YES</span>' : '<span class="badge badge-amber">WARM</span>') + "</td>" +
              "</tr>"
            ))
            .join("")
        : '<tr><td colspan="8" class="empty-state">No live Colab receipts found.</td></tr>';
    }

    const stamp = document.getElementById("telemetry-stamp");
    if (stamp) {
      stamp.innerHTML =
        "<strong>Telemetry Schema:</strong> <code>" + esc(DATA.schema_version || "1.0.0") + "</code> · " +
        "<strong>Source:</strong> Deterministic raw receipt compiler (<code>scripts/build_showcase_data.py</code>) · " +
        "<strong>Zero wall-clock drift</strong> (byte-identical on repeat builds).";
    }
  }

  /* -----------------------------------------------------------------------
   * Boot
   * --------------------------------------------------------------------- */
  function boot() {
    initFontSize();
    initTabs();
    initRoiControls();
    initExperimentControls();
    initTraceFilters();
    initArchitectureControls();
    initPlaybookControls();

    const headerBadge = document.getElementById("header-test-count");
    if (headerBadge) {
      headerBadge.textContent = "TESTS 0–" + Math.max(0, DATA.experiments.length - 1);
    }

    renderOverview();
    renderExperiments();
    renderTraces();
    renderArchitecture();
    renderPlaybook();
    renderRepro();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
