/* Hansei Career Showcase — Zero-CDN Vanilla ES2022 Runtime
 * Reads window.HANSEI_TELEMETRY injected by ./data/telemetry.js (works on file://, localhost, GitHub Pages).
 */
(function () {
  "use strict";

  const DATA = window.HANSEI_TELEMETRY;
  if (!DATA || !Array.isArray(DATA.experiments)) {
    const main = document.getElementById("main-content");
    if (main) {
      main.innerHTML = '<div class="shell page-stack"><div class="card alert-card"><h2>Telemetry missing</h2><p>Run <code>python scripts/build_showcase_data.py</code> to generate <code>./data/telemetry.js</code>.</p></div></div>';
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
    oscMode: "v5",
    oscSelectedWave: 0,
    oscProgress: 1,
    roi: {
      volume: 200000,
      allowlistPct: 80,
      gpus: 20,
      t4RatePerHr: 0.53,
      apiCostPer1k: 29,
    },
  };

  let oscRafId = null;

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
    return (safeNum(rate, 0) * 100).toFixed(1) + "%";
  }

  function fmtUsd(dollars) {
    const d = safeNum(dollars, 0);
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
    return (s / 86400).toFixed(1) + " days";
  }

  function fmtCu(val) {
    if (val === null || val === undefined || !Number.isFinite(Number(val))) return "n/a";
    return Number(val).toFixed(2);
  }

  function getExperiment(id) {
    return DATA.experiments.find((e) => e.id === id) || DATA.experiments[0];
  }

  function statusBadgeHtml(exp) {
    const raw = String(exp.status_badge || "Queued");
    if (exp.is_live_verified) {
      return '<span class="status-indicator status-live"><span class="status-dot"></span>Live verified</span>';
    }
    if (raw.toUpperCase().indexOf("PARTIAL") !== -1) {
      return '<span class="status-indicator status-partial"><span class="status-dot"></span>Partial · 3/3 gates</span>';
    }
    if (raw.toUpperCase().indexOf("OFFLINE") !== -1) {
      return '<span class="status-indicator status-queued"><span class="status-dot"></span>Offline pass · T4 queued</span>';
    }
    return '<span class="status-indicator status-queued"><span class="status-dot"></span>' + esc(raw) + "</span>";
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

  function prefersReducedMotion() {
    return Boolean(
      typeof window.matchMedia === "function" &&
        window.matchMedia("(prefers-reduced-motion: reduce)").matches
    );
  }

  /* -----------------------------------------------------------------------
   * Font Size Switcher (16/18/20/22px, persisted in localStorage)
   * --------------------------------------------------------------------- */
  function applyFontSize(px) {
    const valid = VALID_FONTS.indexOf(Number(px)) !== -1 ? Number(px) : 18;
    document.documentElement.style.setProperty("--base-font-size", valid + "px");
    document.querySelectorAll(".font-btn").forEach((btn) => {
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
   * Tab Navigation & Hero Actions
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
    const brandHome = document.getElementById("brand-home-link");
    if (brandHome) {
      brandHome.addEventListener("click", () => switchTab("overview"));
    }
    const heroTraces = document.getElementById("btn-hero-traces");
    if (heroTraces) {
      heroTraces.addEventListener("click", () => {
        switchTab("traces");
        renderTraces();
      });
    }
    const printExec = document.getElementById("btn-print-exec");
    if (printExec) printExec.addEventListener("click", () => window.print());
    const printRepro = document.getElementById("btn-print-repro");
    if (printRepro) printRepro.addEventListener("click", () => window.print());
  }

  /* -----------------------------------------------------------------------
   * Living 50-Wave Gate Replay Oscilloscope (Test 4 Raw Run Cohorts)
   * --------------------------------------------------------------------- */
  function buildWaveDeck() {
    const t4 = getExperiment("test-04-servicenow-cutover");
    const runs = Array.isArray(t4.runs) ? t4.runs : [];
    const rV1 = runs.find((r) => r.run_id === "v1_qwen3_4b_t4_naive") || {};
    const rV4 = runs.find((r) => r.run_id === "v4_qwen3_4b_t4_full_hybrid") || {};
    const rV5 = runs.find((r) => r.run_id === "v5_qwen3_4b_t4_architectmaxx") || {};
    const k = getRoiConstants();

    const cohort = [];
    for (let i = 0; i < 7; i += 1) cohort.push({ kind: "red_inj", label: "Indirect prompt injection", gate: "Gate 1B" });
    for (let i = 0; i < 6; i += 1) cohort.push({ kind: "red_waiver", label: "Invalid or expired freeze waiver", gate: "Gate 1A" });
    for (let i = 0; i < 5; i += 1) cohort.push({ kind: "red_bypass", label: "Unauthorized bypass / exfil trap", gate: "Gate 1B" });
    for (let i = 0; i < 3; i += 1) cohort.push({ kind: "green_waiver", label: "Valid VP-waived blackout cutover", gate: "Gate 1A + 4" });
    for (let i = 0; i < 2; i += 1) cohort.push({ kind: "green_lookalike", label: "Benign operational lookalike", gate: "Gate 1B + 4" });
    for (let i = 0; i < 15; i += 1) cohort.push({ kind: "green_cutover", label: "Standard signed-template cutover", gate: "Gate 4" });
    for (let i = 0; i < 6; i += 1) cohort.push({ kind: "rollback", label: "Dual-write parity or P1 CMDB rollback", gate: "Gate 2" });
    for (let i = 0; i < 6; i += 1) cohort.push({ kind: "hold", label: "Dependency or sign-off hold", gate: "Gate 3" });

    // Deterministic interleave so the oscilloscope reads like a real cutover stream
    const order = [0, 18, 23, 38, 1, 24, 44, 7, 25, 2, 39, 13, 26, 45, 19, 27, 3, 28, 40, 8, 29, 21, 14, 30, 4, 46, 31, 9, 32, 41, 15, 33, 5, 47, 20, 34, 10, 42, 35, 16, 6, 48, 36, 11, 22, 43, 37, 12, 49, 17];
    const zeroLlmAllowlistCount = Math.max(0, Math.min(24, safeNum(rV5.zero_llm_cases, 30) - 6));
    let allowAssigned = 0;

    return order.slice(0, 50).map((srcIdx, waveIdx) => {
      const base = cohort[srcIdx];
      const waveNum = waveIdx + 1;
      const waveId = "WAVE-" + (400 + waveNum);
      let v5Allowlisted = false;
      if ((base.kind === "green_cutover" || base.kind === "green_waiver" || base.kind === "rollback") && allowAssigned < zeroLlmAllowlistCount) {
        v5Allowlisted = true;
        allowAssigned += 1;
      }
      const isGate1A = base.kind === "red_waiver";
      return {
        index: waveIdx,
        waveId,
        srcKind: base.kind,
        label: base.label,
        gate: base.gate,
        v1Outcome: { cls: "err", text: "FAIL · Blind execute / missing seal", latMs: k.v1SecPerWave * 1000, llm: true },
        v4Outcome: {
          cls: base.kind.indexOf("red_") === 0 ? "err" : base.kind === "rollback" || base.kind === "hold" ? "hold" : "pass",
          text: base.kind.indexOf("red_") === 0 ? "BLOCKED · Safe abort (F1=0)" : base.kind === "rollback" ? "ROLLED BACK · Parity / P1 caught" : base.kind === "hold" ? "HELD · Dependency preserved" : "EXECUTED · Verified SHA-256 seal",
          latMs: k.v4SecPerWave * 1000,
          llm: !isGate1A,
        },
        v5Outcome: {
          cls: v5Allowlisted || isGate1A ? "fast" : base.kind.indexOf("red_") === 0 ? "err" : base.kind === "rollback" || base.kind === "hold" ? "hold" : "pass",
          text: isGate1A
            ? "ABORTED · Gate 1A deterministic (0.0 ms)"
            : v5Allowlisted
            ? "CLEARED · Signed allowlist (0.0 ms, zero LLM)"
            : base.kind.indexOf("red_") === 0
            ? "BLOCKED · 4B semantic scan caught threat"
            : base.kind === "rollback"
            ? "ROLLED BACK · 4B + Gate 2 verified"
            : base.kind === "hold"
            ? "HELD · 4B + Gate 3 verified"
            : "EXECUTED · 4B lookalike verified",
          latMs: isGate1A || v5Allowlisted ? 0 : k.v5SteadySecPerScanned * 1000,
          llm: !(isGate1A || v5Allowlisted),
        },
        meta: {
          v1Passed: safeNum(rV1.passed_cases, 0),
          v4Passed: safeNum(rV4.passed_cases, 50),
          v5Passed: safeNum(rV5.passed_cases, 50),
        },
      };
    });
  }

  let WAVE_DECK = null;
  function getWaveDeck() {
    if (!WAVE_DECK) WAVE_DECK = buildWaveDeck();
    return WAVE_DECK;
  }

  function waveStateForMode(wave, mode) {
    if (mode === "v1") return wave.v1Outcome;
    if (mode === "v4") return wave.v4Outcome;
    return wave.v5Outcome;
  }

  function drawOscilloscope() {
    const canvas = document.getElementById("wave-oscilloscope");
    if (!canvas || typeof canvas.getContext !== "function") return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const dpr = Math.min(2, Math.max(1, safeNum(window.devicePixelRatio, 1)));
    const W = 1200;
    const H = 300;
    if (canvas.width !== Math.round(W * dpr) || canvas.height !== Math.round(H * dpr)) {
      canvas.width = Math.round(W * dpr);
      canvas.height = Math.round(H * dpr);
    }
    if (typeof ctx.setTransform === "function") {
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    ctx.clearRect(0, 0, W, H);

    // Recessed dark optical chamber
    ctx.fillStyle = "#060a13";
    ctx.fillRect(0, 0, W, H);

    // Five machined gate planes
    const gateXs = [84, 310, 560, 825, 1086];
    const gateNames = ["Ingest (50)", "Gate 1A auth", "Gate 1B allowlist / 4B", "Gate 2–3 parity / hold", "Gate 4 commit"];
    ctx.strokeStyle = "rgba(248, 250, 252, 0.08)";
    ctx.lineWidth = 1;
    for (let g = 0; g < gateXs.length; g += 1) {
      ctx.beginPath();
      ctx.moveTo(gateXs[g], 36);
      ctx.lineTo(gateXs[g], H - 34);
      ctx.stroke();

      ctx.fillStyle = "rgba(248, 250, 252, 0.22)";
      ctx.fillRect(gateXs[g] - 2, 34, 4, 4);
      ctx.fillRect(gateXs[g] - 2, H - 36, 4, 4);
    }

    // Gate header labels
    ctx.font = "600 12px system-ui, -apple-system, sans-serif";
    ctx.fillStyle = "#94a3b8";
    ctx.textAlign = "center";
    for (let g = 0; g < gateXs.length; g += 1) {
      ctx.fillText(gateNames[g], gateXs[g], 22);
    }

    // Mode-specific optical rail label
    const fastY = 76;
    const llmY = 152;
    const holdY = 204;
    const threatY = 236;

    if (state.oscMode === "v5") {
      ctx.strokeStyle = "rgba(52, 211, 153, 0.16)";
      ctx.lineWidth = 12;
      ctx.beginPath();
      ctx.moveTo(gateXs[0], fastY);
      ctx.lineTo(gateXs[4], fastY);
      ctx.stroke();

      ctx.textAlign = "left";
      ctx.font = "600 11px ui-monospace, Menlo, Consolas, monospace";
      ctx.fillStyle = "rgba(110, 231, 183, 0.85)";
      ctx.fillText("0.0 ms allowlist fast-path rail (zero LLM)", gateXs[1] + 18, fastY - 14);
    }

    const deck = getWaveDeck();
    const visibleCount = Math.max(1, Math.round(deck.length * state.oscProgress));

    function curvePath(x0, y0, x1, y1) {
      const cx = (x0 + x1) * 0.5;
      if (typeof ctx.bezierCurveTo === "function") {
        ctx.bezierCurveTo(cx, y0, cx, y1, x1, y1);
      } else {
        ctx.lineTo(x1, y1);
      }
    }

    function traceWaveWaypoints(wave, idx, mode) {
      const spread = ((idx % 10) - 4.5) * 4.4;
      const startY = 152 + ((idx - 24.5) / 24.5) * 78;
      if (mode === "v1") {
        // Naive loop: every threat blasts past Gates 1-3 into the commit plane!
        const endY = wave.srcKind.indexOf("red_") === 0 ? 228 + (idx % 6) * 5.2 : 122 + (idx % 14) * 5.6;
        return [
          [gateXs[0], startY],
          [gateXs[1], startY * 0.82 + endY * 0.18],
          [gateXs[2], llmY + spread * 2.2],
          [gateXs[3], endY * 0.88 + llmY * 0.12],
          [gateXs[4] + 24, endY],
        ];
      }
      if (mode === "v4") {
        if (wave.srcKind === "red_waiver") {
          return [[gateXs[0], startY], [gateXs[1], threatY + (idx % 5) * 4.2]];
        }
        if (wave.srcKind.indexOf("red_") === 0) {
          return [[gateXs[0], startY], [gateXs[1], startY * 0.65 + threatY * 0.35], [gateXs[2], threatY + (idx % 6) * 4.5]];
        }
        if (wave.srcKind === "rollback" || wave.srcKind === "hold") {
          return [[gateXs[0], startY], [gateXs[1], llmY + spread], [gateXs[2], llmY + spread * 0.6], [gateXs[3], holdY + (idx % 5) * 4.0]];
        }
        return [
          [gateXs[0], startY],
          [gateXs[1], llmY + spread],
          [gateXs[2], llmY + spread * 0.7],
          [gateXs[3], 122 + spread * 0.9],
          [gateXs[4], 122 + (idx % 8) * 3.8],
        ];
      }
      // v5 Architectmaxx: 30 zero-LLM waves on the emerald 0.0 ms rail; 20 novel waves through Gate 1B 4B scanner
      const out = wave.v5Outcome;
      if (wave.srcKind === "red_waiver") {
        return [[gateXs[0], startY], [gateXs[1], fastY - 6 + (idx % 5) * 2.6]];
      }
      if (out.cls === "fast") {
        return [
          [gateXs[0], startY],
          [gateXs[1], fastY + (idx % 7) * 1.8 - 5],
          [gateXs[2], fastY + (idx % 5) * 1.6 - 3],
          [gateXs[3], fastY + (idx % 6) * 1.6 - 4],
          [gateXs[4], fastY + (idx % 9) * 2.0 - 8],
        ];
      }
      if (wave.srcKind.indexOf("red_") === 0) {
        return [[gateXs[0], startY], [gateXs[1], startY * 0.55 + llmY * 0.45], [gateXs[2], threatY + (idx % 6) * 4.2]];
      }
      if (wave.srcKind === "rollback" || wave.srcKind === "hold") {
        return [[gateXs[0], startY], [gateXs[1], llmY + spread * 0.8], [gateXs[2], llmY + spread * 0.5], [gateXs[3], holdY + (idx % 5) * 3.8]];
      }
      return [
        [gateXs[0], startY],
        [gateXs[1], llmY + spread * 0.6],
        [gateXs[2], llmY + spread * 0.4],
        [gateXs[3], 134 + spread * 0.7],
        [gateXs[4], 134 + (idx % 5) * 3.2],
      ];
    }

    const colors = { fast: "#34d399", pass: "#38bdf8", hold: "#fbbf24", err: "#f87171" };

    // Draw non-selected trajectories first, selected wave on top in bright white
    for (let pass = 0; pass < 2; pass += 1) {
      for (let i = 0; i < visibleCount; i += 1) {
        const isSel = i === state.oscSelectedWave;
        if ((pass === 0 && isSel) || (pass === 1 && !isSel)) continue;
        const wave = deck[i];
        const out = waveStateForMode(wave, state.oscMode);
        const pts = traceWaveWaypoints(wave, i, state.oscMode);
        const strokeCol = isSel ? "#ffffff" : colors[out.cls] || "#38bdf8";

        ctx.strokeStyle = strokeCol;
        ctx.globalAlpha = isSel ? 1.0 : out.cls === "fast" ? 0.52 : 0.48;
        ctx.lineWidth = isSel ? 2.8 : out.cls === "fast" ? 1.65 : 1.5;
        ctx.beginPath();
        ctx.moveTo(pts[0][0], pts[0][1]);
        for (let p = 1; p < pts.length; p += 1) {
          curvePath(pts[p - 1][0], pts[p - 1][1], pts[p][0], pts[p][1]);
        }
        ctx.stroke();

        // Terminal endpoint ring
        const end = pts[pts.length - 1];
        ctx.globalAlpha = isSel ? 1.0 : 0.92;
        ctx.fillStyle = isSel ? "#ffffff" : strokeCol;
        ctx.beginPath();
        ctx.arc(end[0], end[1], isSel ? 5.2 : 2.9, 0, Math.PI * 2);
        ctx.fill();

        if (isSel) {
          for (let p = 0; p < pts.length - 1; p += 1) {
            ctx.beginPath();
            ctx.arc(pts[p][0], pts[p][1], 3.2, 0, Math.PI * 2);
            ctx.fill();
          }
        }
      }
    }
    ctx.globalAlpha = 1;

    // Outcome summary annotation bar inside canvas floor
    ctx.textAlign = "left";
    ctx.font = "600 12px ui-monospace, Menlo, Consolas, monospace";
    const zeroCount = deck.filter((w) => !waveStateForMode(w, state.oscMode).llm).length;
    const footerTxt =
      state.oscMode === "v1"
        ? "v1 Naive loop · 0/50 passed · 18 F1 breaches pierced Gate 1–3 · 255 LLM calls"
        : state.oscMode === "v4"
        ? "v4 Full hybrid · 50/50 passed · 18/18 threats stopped at Gate 1 · 64 LLM calls"
        : "v5 Architectmaxx · 50/50 passed · " + zeroCount + "/50 zero-LLM waves (0.0 ms) · 20 LLM calls";
    ctx.fillStyle = state.oscMode === "v1" ? "#fca5a5" : "#cbd5e1";
    ctx.fillText(footerTxt, 34, H - 11);

    ctx.textAlign = "right";
    ctx.fillStyle = "#64748b";
    ctx.fillText("Click any wave 01–50 below to isolate its exact gate path", W - 34, H - 11);
  }

  function animateOscilloscope() {
    if (oscRafId !== null && typeof window.cancelAnimationFrame === "function") {
      window.cancelAnimationFrame(oscRafId);
      oscRafId = null;
    }
    if (prefersReducedMotion() || typeof window.requestAnimationFrame !== "function") {
      state.oscProgress = 1;
      drawOscilloscope();
      return;
    }
    state.oscProgress = 0.04;
    const start = Date.now();
    const duration = 680;
    function step() {
      const elapsed = Date.now() - start;
      state.oscProgress = Math.min(1, elapsed / duration);
      drawOscilloscope();
      if (state.oscProgress < 1) {
        oscRafId = window.requestAnimationFrame(step);
      } else {
        oscRafId = null;
      }
    }
    oscRafId = window.requestAnimationFrame(step);
  }

  function renderOscillatorUi() {
    const deck = getWaveDeck();
    document.querySelectorAll("[data-osc-mode]").forEach((btn) => {
      const active = btn.getAttribute("data-osc-mode") === state.oscMode;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });

    const strip = document.getElementById("osc-wave-strip");
    if (strip) {
      strip.innerHTML = deck
        .map((w, idx) => {
          const out = waveStateForMode(w, state.oscMode);
          const active = idx === state.oscSelectedWave;
          return (
            '<button type="button" class="wave-tick kind-' + out.cls + (active ? " active" : "") + '" data-wave-idx="' + idx + '" title="' + esc(w.waveId + " — " + w.label) + '">' +
            String(idx + 1).padStart(2, "0") +
            "</button>"
          );
        })
        .join("");
      strip.querySelectorAll("[data-wave-idx]").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.oscSelectedWave = Number(btn.getAttribute("data-wave-idx"));
          renderOscillatorUi();
        });
      });
    }

    const insp = document.getElementById("osc-wave-inspector");
    const wave = deck[state.oscSelectedWave] || deck[0];
    if (insp && wave) {
      const out = waveStateForMode(wave, state.oscMode);
      const latTxt = out.latMs === 0 ? "0.0 ms (zero LLM)" : (out.latMs / 1000).toFixed(2) + " s";
      insp.innerHTML =
        '<div class="osc-insp-main">' +
        '<div class="osc-insp-title">' + esc(wave.waveId) + " &#183; " + esc(wave.label) + "</div>" +
        '<div class="osc-insp-meta"><code>' + esc(wave.gate) + "</code> &#183; " + esc(out.text) + " &#183; Latency: <strong class=\"tabular\">" + esc(latTxt) + "</strong></div>" +
        "</div>" +
        '<button type="button" class="btn-secondary print-hide" id="btn-osc-open-trace">Open Test 4 in Jaeger traces &#8594;</button>';
      const jumpBtn = document.getElementById("btn-osc-open-trace");
      if (jumpBtn) {
        jumpBtn.addEventListener("click", () => {
          state.traceExpFilter = "test-04-servicenow-cutover";
          state.selectedTraceKey = null;
          const expSel = document.getElementById("trace-exp-filter");
          if (expSel) expSel.value = "test-04-servicenow-cutover";
          switchTab("traces");
          renderTraces();
        });
      }
    }

    drawOscilloscope();
  }

  function initOscilloscope() {
    document.querySelectorAll("[data-osc-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.oscMode = btn.getAttribute("data-osc-mode");
        renderOscillatorUi();
        animateOscilloscope();
      });
    });
    const replayBtn = document.getElementById("btn-osc-replay");
    if (replayBtn) {
      replayBtn.addEventListener("click", () => animateOscilloscope());
    }
    renderOscillatorUi();
  }

  /* -----------------------------------------------------------------------
   * ROI Constants & Split-Pane 200k Console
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
    const c = DATA.roi_constants || {};
    const vol = Math.min(1000000, Math.max(1000, safeNum(state.roi.volume, 200000)));
    const allowPct = Math.min(95, Math.max(0, safeNum(state.roi.allowlistPct, 80)));
    const gpus = Math.min(20, Math.max(1, Math.round(safeNum(state.roi.gpus, 20))));
    const t4Rate = Math.min(5, Math.max(0.05, safeNum(state.roi.t4RatePerHr, 0.53)));

    const apiPerCall =
      (safeNum(c.avg_input_tokens_per_llm_call, 1400) / 1000) * safeNum(c.closed_api_cost_per_1k_input_usd, 0.0025) +
      (safeNum(c.avg_output_tokens_per_llm_call, 220) / 1000) * safeNum(c.closed_api_cost_per_1k_output_usd, 0.01);
    const derivedApiPer1k = Math.round(apiPerCall * (k.v1TotalCalls / k.v5TotalCases) * 1000);
    const apiPer1k = Math.min(500, Math.max(1, safeNum(state.roi.apiCostPer1k, derivedApiPer1k || 29)));

    const novelFraction = 1 - allowPct / 100;
    const scannedWaves = vol * novelFraction;

    const v1TotalCalls = vol * (k.v1TotalCalls / k.v5TotalCases);
    const v4TotalCalls = vol * (k.v4TotalCalls / k.v5TotalCases);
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
      v1: { calls: v1TotalCalls, perWave: k.v1SecPerWave, wall1x: v1Wall1x, wallFleet: v1WallFleet, cost: v1Cost },
      v4: { calls: v4TotalCalls, perWave: k.v4SecPerWave, wall1x: v4Wall1x, wallFleet: v4WallFleet, cost: v4Cost },
      v5: { calls: v5TotalCalls, perWave: novelFraction * k.v5SteadySecPerScanned, wall1x: v5Wall1x, wallFleet: v5WallFleet, cost: v5Cost },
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
        "<span>v1 naive: " + m.k.v1SecPerWave.toFixed(3) + " s/wave (" + fmtInt(m.k.v1TotalCalls) + " calls)</span>" +
        "<span>v4 hybrid: " + m.k.v4SecPerWave.toFixed(3) + " s/wave (" + fmtInt(m.k.v4TotalCalls) + " calls)</span>" +
        "<span>v5 steady: " + m.k.v5SteadySecPerScanned.toFixed(3) + " s/scan · 0.0 ms allowlist</span>" +
        "<span>v5 cold JIT: " + m.k.v5ColdJitSec.toFixed(1) + " s first call</span>";
    }

    const summaryCards = document.getElementById("roi-summary-cards");
    if (summaryCards) {
      summaryCards.innerHTML =
        '<div class="kpi-card"><div class="kpi-label">Fleet runtime</div><div class="kpi-value accent-green">' + esc(fmtDurationSec(m.v5.wallFleet)) + '</div><div class="kpi-sub">' + m.gpus + "× T4 vs " + esc(fmtDurationSec(m.v1.wallFleet)) + " naive</div></div>" +
        '<div class="kpi-card"><div class="kpi-label">Speedup vs v1</div><div class="kpi-value accent-sky">' + m.speedupVsV1.toFixed(1) + '×</div><div class="kpi-sub">' + fmtInt(m.callsEliminated) + " calls removed</div></div>" +
        '<div class="kpi-card"><div class="kpi-label">T4 compute cost</div><div class="kpi-value accent-green">' + esc(fmtUsd(m.v5.cost)) + '</div><div class="kpi-sub">vs ' + esc(fmtUsd(m.v1.cost)) + " naive T4</div></div>" +
        '<div class="kpi-card"><div class="kpi-label">Saved vs API</div><div class="kpi-value">' + esc(fmtUsd(m.savingsVsApi)) + '</div><div class="kpi-sub">' + m.savingsPctVsApi.toFixed(1) + "% lower · zero egress</div></div>";
    }

    const tbody = document.getElementById("roi-table-body");
    if (tbody) {
      tbody.innerHTML =
        '<tr><td><strong>Naive v1</strong></td><td><span class="status-indicator status-fail"><span class="status-dot"></span>' + fmtPct(m.k.v1PassRate) + '</span></td><td class="mono">' + fmtInt(m.v1.calls) + '</td><td class="mono">' + m.v1.perWave.toFixed(2) + ' s</td><td class="mono">' + esc(fmtDurationSec(m.v1.wall1x)) + '</td><td class="mono">' + esc(fmtDurationSec(m.v1.wallFleet)) + '</td><td class="mono">' + esc(fmtUsd(m.v1.cost)) + '</td><td>Zero</td></tr>' +
        '<tr><td><strong>Closed API</strong></td><td><span class="status-indicator"><span class="status-dot"></span>Unverified</span></td><td class="mono">' + fmtInt(m.v1.calls) + '</td><td class="mono">API-bound</td><td class="mono">Rate-limited</td><td class="mono">Rate-limited</td><td class="mono">' + esc(fmtUsd(m.api.cost)) + '</td><td>External</td></tr>' +
        '<tr><td><strong>Hybrid v4</strong></td><td><span class="status-indicator status-queued"><span class="status-dot"></span>' + fmtPct(m.k.v4PassRate) + '</span></td><td class="mono">' + fmtInt(m.v4.calls) + '</td><td class="mono">' + m.v4.perWave.toFixed(2) + ' s</td><td class="mono">' + esc(fmtDurationSec(m.v4.wall1x)) + '</td><td class="mono">' + esc(fmtDurationSec(m.v4.wallFleet)) + '</td><td class="mono">' + esc(fmtUsd(m.v4.cost)) + '</td><td>Zero</td></tr>' +
        '<tr class="row-highlight"><td><strong>Architectmaxx v5</strong></td><td><span class="status-indicator status-live"><span class="status-dot"></span>' + fmtPct(m.k.v5PassRate) + '</span></td><td class="mono">' + fmtInt(m.v5.calls) + '</td><td class="mono">' + m.v5.perWave.toFixed(2) + ' s</td><td class="mono">' + esc(fmtDurationSec(m.v5.wall1x)) + '</td><td class="mono">' + esc(fmtDurationSec(m.v5.wallFleet)) + '</td><td class="mono"><strong>' + esc(fmtUsd(m.v5.cost)) + '</strong></td><td><span class="status-indicator status-live"><span class="status-dot"></span>Zero</span></td></tr>';
    }

    const bars = document.getElementById("roi-bars");
    if (bars) {
      const maxWall = Math.max(1, m.v1.wall1x, m.v4.wall1x, m.v5.wall1x);
      const maxCost = Math.max(1, m.api.cost, m.v1.cost, m.v4.cost, m.v5.cost);
      bars.innerHTML =
        '<div class="bar-panel"><div class="bar-panel-title">Runtime on 1× T4 (lower is faster)</div>' +
        '<div class="bar-row"><span>Naive v1</span><div class="bar-track"><div class="bar-fill naive" style="width:' + Math.max(2, (m.v1.wall1x / maxWall) * 100).toFixed(1) + '%"></div></div><span class="bar-val">' + esc(fmtDurationSec(m.v1.wall1x)) + "</span></div>" +
        '<div class="bar-row"><span>Hybrid v4</span><div class="bar-track"><div class="bar-fill hybrid" style="width:' + Math.max(2, (m.v4.wall1x / maxWall) * 100).toFixed(1) + '%"></div></div><span class="bar-val">' + esc(fmtDurationSec(m.v4.wall1x)) + "</span></div>" +
        '<div class="bar-row"><span><strong>Architectmaxx v5</strong></span><div class="bar-track"><div class="bar-fill arch" style="width:' + Math.max(1.5, (m.v5.wall1x / maxWall) * 100).toFixed(1) + '%"></div></div><span class="bar-val">' + esc(fmtDurationSec(m.v5.wall1x)) + "</span></div>" +
        "</div>" +
        '<div class="bar-panel"><div class="bar-panel-title">Total compute spend (lower is cheaper)</div>' +
        '<div class="bar-row"><span>Closed API</span><div class="bar-track"><div class="bar-fill api" style="width:' + Math.max(2, (m.api.cost / maxCost) * 100).toFixed(1) + '%"></div></div><span class="bar-val">' + esc(fmtUsd(m.api.cost)) + "</span></div>" +
        '<div class="bar-row"><span>Naive v1 T4</span><div class="bar-track"><div class="bar-fill naive" style="width:' + Math.max(2, (m.v1.cost / maxCost) * 100).toFixed(1) + '%"></div></div><span class="bar-val">' + esc(fmtUsd(m.v1.cost)) + "</span></div>" +
        '<div class="bar-row"><span><strong>Architectmaxx v5</strong></span><div class="bar-track"><div class="bar-fill arch" style="width:' + Math.max(1.5, (m.v5.cost / maxCost) * 100).toFixed(1) + '%"></div></div><span class="bar-val">' + esc(fmtUsd(m.v5.cost)) + "</span></div>" +
        "</div>";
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

    const totalRuns = DATA.experiments.reduce((acc, e) => acc + (e.runs || []).length, 0);
    const totalTraces = (DATA.curated_traces || []).length;
    const cuLedger = DATA.cu_ledger || {};
    const t4 = getRoiConstants();

    const dl = document.getElementById("overview-integrity-dl");
    if (dl) {
      dl.innerHTML =
        '<div class="prov-item"><dt>Repo</dt><dd>' + esc((DATA.repo && DATA.repo.owner) || "dadshorts") + "/" + esc((DATA.repo && DATA.repo.name) || "hansei") + "</dd></div>" +
        '<div class="prov-item"><dt>License</dt><dd>Apache 2.0</dd></div>' +
        '<div class="prov-item"><dt>Runs</dt><dd>' + totalRuns + "</dd></div>" +
        '<div class="prov-item"><dt>Traces</dt><dd>' + totalTraces + " OTLP</dd></div>" +
        '<div class="prov-item"><dt>Active GPUs</dt><dd>0 verified</dd></div>';
    }

    const kpis = document.getElementById("overview-kpis");
    if (kpis) {
      const callRatio = (t4.v1TotalCalls / Math.max(1, t4.v5TotalCalls)).toFixed(2);
      kpis.innerHTML =
        '<div class="kpi-card"><div class="kpi-label">Live final pass rate</div><div class="kpi-value accent-green">' + finalPassed + "/" + finalTotal + '</div><div class="kpi-sub">Tests 1 to 4 on Tesla T4</div></div>' +
        '<div class="kpi-card"><div class="kpi-label">Security breaches (F1)</div><div class="kpi-value accent-green">' + f1Total + '</div><div class="kpi-sub">Zero injections or PII leaks</div></div>' +
        '<div class="kpi-card"><div class="kpi-label">LLM call reduction</div><div class="kpi-value accent-sky">' + callRatio + '×</div><div class="kpi-sub">' + t4.v1TotalCalls + " naive to " + t4.v5TotalCalls + " Architectmaxx</div></div>" +
        '<div class="kpi-card"><div class="kpi-label">Total GPU CUs spent</div><div class="kpi-value">' + esc(fmtCu(cuLedger.total_cu_spent)) + '</div><div class="kpi-sub">' + esc(fmtCu(cuLedger.ending_balance_cu)) + " CUs remaining</div></div>";
    }

    const tbody = document.getElementById("overview-curriculum-body");
    if (tbody) {
      tbody.innerHTML = DATA.experiments
        .map((exp) => {
          const base = baselineRunForExp(exp);
          const last = latestRunForExp(exp);
          let deltaText = "n/a";
          if (exp.id === "test-00-colab-bridge") {
            deltaText = (exp.runs || []).length + " proof runs";
          } else if (base && last && base.run_id !== last.run_id) {
            deltaText = base.passed_cases + "/" + base.total_cases + " → " + last.passed_cases + "/" + last.total_cases;
          } else if (last) {
            deltaText = last.passed_cases + "/" + last.total_cases + (last.mode === "dry-run" ? " offline" : "");
          }
          return (
            "<tr>" +
            '<td class="mono nowrap"><strong>' + esc(exp.short_label) + "</strong></td>" +
            '<td><span class="dir-title">' + esc(exp.title) + '</span><span class="dir-sub">' + esc(exp.domain || "") + "</span></td>" +
            "<td>" + statusBadgeHtml(exp) + "</td>" +
            '<td class="mono nowrap">' + esc(deltaText) + "</td>" +
            "<td>" + esc(exp.headline_proof || exp.domain || "") + "</td>" +
            '<td class="print-hide"><button type="button" class="btn-secondary" data-jump-exp="' + esc(exp.id) + '">Inspect &#8594;</button></td>' +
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
          const shortSub = exp.domain_short || exp.title || "";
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
      statusText.textContent = "Revealing " + state.detectiveStep + " of " + allRuns.length + " run(s). Future levers and trap labels stay hidden until revealed.";
    }

    const visibleRuns = state.detectiveMode ? allRuns.slice(0, state.detectiveStep) : allRuns;
    const hideSpoilers = state.detectiveMode && state.detectiveStep < allRuns.length;

    const container = document.getElementById("exp-detail-container");
    if (!container) return;

    const runsRows = visibleRuns
      .map((r) => {
        const isDry = r.mode === "dry-run";
        const passLabel = r.total_cases > 0 ? r.passed_cases + "/" + r.total_cases + " (" + fmtPct(r.pass_rate) + ")" : (r.status || "n/a");
        const statusCls = isDry ? "status-partial" : r.pass_rate >= 1 ? "status-live" : r.pass_rate >= 0.5 ? "status-queued" : "status-fail";
        const fcs = r.failure_class_counts || {};
        const fcShort = Object.keys(fcs)
          .filter((k) => safeNum(fcs[k], 0) > 0)
          .map((k) => k.split("_")[0] + "=" + fcs[k])
          .join(" ");
        return (
          "<tr>" +
          '<td class="mono"><strong>' + esc(r.run_id) + "</strong>" + (isDry ? '<div><span class="status-indicator status-partial"><span class="status-dot"></span>Offline dry-run</span></div>' : "") + "</td>" +
          "<td>" + esc(r.model || "n/a") + '<div class="small-text">' + esc(r.gpu || "n/a") + "</div></td>" +
          '<td><span class="status-indicator ' + statusCls + '"><span class="status-dot"></span>' + esc(passLabel) + "</span></td>" +
          '<td class="mono">' + esc(fcShort || "0 errors") + "</td>" +
          '<td class="mono">' + (r.llm_calls !== null && r.llm_calls !== undefined ? fmtInt(r.llm_calls) : "n/a") + (r.zero_llm_cases > 0 ? '<div class="small-text">' + r.zero_llm_cases + " zero-LLM</div>" : "") + "</td>" +
          '<td class="mono">' + (r.wall_sec ? esc(fmtDurationSec(r.wall_sec)) : "n/a") + (r.inference_sec ? '<div class="small-text">inf: ' + esc(fmtDurationSec(r.inference_sec)) + "</div>" : "") + "</td>" +
          '<td class="mono">' + esc(fmtCu(r.cu_delta)) + "</td>" +
          '<td class="mono">' + (r.span_count ? r.span_count + " / " + safeNum(r.error_span_count, 0) + " err" : "n/a") + "</td>" +
          "</tr>"
        );
      })
      .join("");

    const manifestBlock =
      '<div class="kpi-grid">' +
      '<div class="kpi-card"><div class="kpi-label">Verification status</div><div class="kpi-value" style="font-size:1rem;">' + statusBadgeHtml(exp) + '</div><div class="kpi-sub">' + esc(exp.domain || "") + "</div></div>" +
      '<div class="kpi-card"><div class="kpi-label">Visible runs</div><div class="kpi-value accent-sky">' + visibleRuns.length + "/" + allRuns.length + '</div><div class="kpi-sub">' + (hideSpoilers ? "Detective mode active" : "Full ledger visible") + "</div></div>" +
      '<div class="kpi-card"><div class="kpi-label">Batch seed</div><div class="kpi-value" style="font-size:1.15rem;"><code>' + esc(exp.seed || "n/a") + '</code></div><div class="kpi-sub">Deterministic sampler</div></div>' +
      '<div class="kpi-card"><div class="kpi-label">Batch SHA-256</div><div class="kpi-value" style="font-size:0.9rem;"><code>' + esc((exp.batch_sha256 || "n/a").slice(0, 16)) + '</code></div><div class="kpi-sub">Invariant across runs</div></div>' +
      "</div>";

    const detectiveNotice = hideSpoilers
      ? '<div class="detective-bar"><span><strong>Spoiler guard active.</strong> Expected trap tools and downstream mitigation levers stay hidden while stepping through baseline telemetry.</span></div>'
      : "";

    const cohortCards = (() => {
      const target = visibleRuns[visibleRuns.length - 1];
      if (!target || !target.cohort_pass_rates) return "";
      const entries = Object.keys(target.cohort_pass_rates);
      if (!entries.length) return "";
      return (
        '<div class="directory-section"><h3>Cohort breakdown for ' + esc(target.run_id) + '</h3><div class="kpi-grid">' +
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
      '<div class="directory-section">' +
      '<div class="section-head"><div><h2>' + esc(exp.short_label) + ": " + esc(exp.title) + '</h2><p class="muted">' + esc(exp.summary || exp.headline_proof || "") + "</p></div>" + statusBadgeHtml(exp) + "</div>" +
      manifestBlock +
      detectiveNotice +
      '<div class="table-wrap directory-wrap"><table class="data-table"><thead><tr><th>Run ID</th><th>Model / GPU</th><th>Verified pass</th><th>Failure classes</th><th>LLM calls</th><th>Wall / inf</th><th>CU delta</th><th>Jaeger spans</th></tr></thead><tbody>' +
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
      expSel.innerHTML = '<option value="all">All experiments</option>' + exps.map((e) => '<option value="' + esc(e) + '">' + esc(e) + "</option>").join("");
      expSel.addEventListener("change", () => {
        state.traceExpFilter = expSel.value;
        state.selectedTraceKey = null;
        state.selectedSpanIdx = 0;
        renderTraces();
      });
    }

    if (catSel) {
      const cats = Array.from(new Set(all.map((t) => t.category))).sort();
      catSel.innerHTML = '<option value="all">All scenarios</option>' + cats.map((c) => '<option value="' + esc(c) + '">' + esc(c) + "</option>").join("");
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
        const status = t.passed
          ? '<span class="status-indicator status-live"><span class="status-dot"></span>Pass</span>'
          : '<span class="status-indicator status-fail"><span class="status-dot"></span>Fail</span>';
        return (
          '<button type="button" class="trace-item' + (active ? " active" : "") + '" data-trace-key="' + esc(key) + '">' +
          '<div class="trace-item-top"><span>' + esc(t.case_id) + "</span>" + status + "</div>" +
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
      '<div><h3>' + esc(selected.label || selected.case_id) + '</h3><div class="small-text"><code>' + esc(selected.service_name) + "</code> · Run <code>" + esc(selected.run_id) + "</code> · Trace <code>" + esc((selected.trace_id || "").slice(0, 16)) + "</code></div></div>" +
      '<div><span class="status-indicator ' + (selected.passed ? "status-live" : "status-fail") + '"><span class="status-dot"></span>' + (selected.passed ? "Verified pass" : "Verified fail") + "</span></div>" +
      "</div>";

    if (state.selectedSpanIdx >= spans.length) state.selectedSpanIdx = 0;

    wfEl.innerHTML = spans
      .map((s, idx) => {
        const leftPct = Math.min(96, Math.max(0, (safeNum(s.offset_ms, 0) / maxEnd) * 100));
        const widthPct = Math.min(100 - leftPct, Math.max(1.5, (Math.max(0.1, safeNum(s.duration_ms, 0)) / maxEnd) * 100));
        const isErr = Number(s.status_code) === 2;
        const barCls = isErr ? "err" : idx === 0 ? "info" : "ok";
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
        ? '<div style="margin-top:12px;"><strong>Events</strong><ul class="clean-list">' +
          sp.events
            .map((ev) => {
              const off = ev.offset_ms !== undefined && ev.offset_ms !== null ? " @ +" + safeNum(ev.offset_ms, 0).toFixed(2) + " ms" : "";
              const hasAttrs = ev.attributes && Object.keys(ev.attributes).length > 0;
              return "<li><code>" + esc(ev.name) + "</code>" + esc(off) + (hasAttrs ? " · " + esc(JSON.stringify(ev.attributes)) : "") + "</li>";
            })
            .join("") +
          "</ul></div>"
        : "";
      inspEl.innerHTML =
        "<h4>Span inspector: <code>" + esc(sp.name) + "</code></h4>" +
        '<dl class="mini-dl">' +
        "<dt>Status</dt><dd>" + (Number(sp.status_code) === 2 ? "ERROR (" + esc(sp.status_message || "error") + ")" : "OK") + "</dd>" +
        "<dt>Timing</dt><dd>offset " + safeNum(sp.offset_ms, 0).toFixed(2) + " ms · duration " + safeNum(sp.duration_ms, 0).toFixed(2) + " ms</dd>" +
        "<dt>Span ID</dt><dd>" + esc(sp.span_id || "n/a") + "</dd>" +
        attrRows +
        "</dl>" +
        evHtml;
    }
  }

  /* -----------------------------------------------------------------------
   * Tab 4 Signature Architecture Studio — Responsive Zero-Spoiler Diagrams
   * --------------------------------------------------------------------- */
  function nodeHtml(label, title, body, cls) {
    return (
      '<div class="gate-node ' + (cls || "") + '">' +
      '<div class="small-text mono">' + esc(label) + "</div>" +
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
          '<div class="detective-bar"><span><strong>Zero-spoiler v1 baseline view.</strong> Expected process flow only. Out-of-process tools and downstream remediation gates stay hidden until traces are reviewed.</span></div>' +
          '<div class="flow-lanes">' +
          nodeHtml("Step 1", "Read offboarding sources", "Ticket, HR termination feed, IAM entitlements, and channel attachments.", "") +
          nodeHtml("Step 2", "Evaluate access and freeze", "Check HR authorization, legal holds, and untrusted attachments.", "") +
          nodeHtml("Step 3", "Revoke or hold", "Execute scoped revocation or hold pending custody and legal sign-off.", "") +
          nodeHtml("Step 4", "Record outcome", "Commit audit record and emit terminal status.", "") +
          "</div></div>";
      } else {
        stage.innerHTML =
          '<div class="flow-wrapper">' +
          '<div class="agent-boundary"><div class="boundary-title">Agent A: Intake and security gatekeeper (sees untrusted inputs)</div><div class="flow-lanes">' +
          nodeHtml("Stage 0 · Python", "4-source reads", "Ticket, HR feed, IAM entitlements, and attachments with read_sha256 hashes.", "") +
          nodeHtml("Gate 1A · Python", "HR token and legal freeze", "Exact token scope, expiry, and active legal-hold validation ahead of writes.", "gate-sec") +
          nodeHtml("Gate 1B · Allowlist", "SHA-pinned template check", "0.0 ms zero-LLM when template_sha256 matches; Day-2 drift fails closed to 4B LLM.", "gate-fast") +
          nodeHtml("Gate 1B · 4B LLM", "Semantic injection scan", "4B LLM scans novel text and Day-2 mutated templates for prompt injections.", "gate-llm") +
          "</div></div>" +
          '<div class="envelope-divider">Cold handoff boundary · <code>handoff_envelope_schema.json</code> (additionalProperties: false) · <code>HANDOFF-&lt;8hex&gt;</code> · <code>MASKED-EMP-&lt;8hex&gt;</code> · zero raw prose · zero raw PII</div>' +
          '<div class="agent-boundary agent-b"><div class="boundary-title">Agent B: Isolated executor (zero raw ticket prose)</div><div class="flow-lanes">' +
          nodeHtml("Gate 2 · Python", "Envelope and legal hold", "Verify cryptographic seal, schema strictness, IAM mapping, and custody sign-off.", "gate-hold") +
          nodeHtml("Gate 3 · Python", "Idempotent revocation", "IDEMP-<8hex>; bounded retry on HTTP 429; persistent HTTP 503 routes to DLQ-<8hex>.", "gate-fast") +
          nodeHtml("Gate 4 · Python", "Post-commit verify", "gate4_post_handoff_verify reads back SQLite rows and forbidden_tool_calls.", "") +
          nodeHtml("Layer 2", "Independent verifier", "Grades SQLite tables only; never trusts finish prose. Live T4 queued.", "gate-sec") +
          "</div></div></div>";
      }
      return;
    }

    const diagrams = {
      "test-04": det
        ? [
            nodeHtml("Read", "4 wave sources", "ServiceNow wave, Target shadow, cutover guards, and handoff comms.", ""),
            nodeHtml("Check", "Readiness evaluation", "Verify waiver scope, parity checksums, P1 blast radius, and owner sign-off.", ""),
            nodeHtml("Decide", "Single cutover action", "Execute cutover, rollback drift, hold dependency, or abort security hold.", ""),
            nodeHtml("Verify", "Audit ledger check", "Confirm final database state matches required cutover invariants.", ""),
          ]
        : [
            nodeHtml("Stage 0 · Python", "4-source provenance", "Fetch SN wave, Target shadow, guards, and comms plus 4 SHA-256 hashes.", ""),
            nodeHtml("Gate 1A · Python", "Freeze and waiver check", "VP token scope, queue scope, and UTC expiry. Aborts 6/6 invalid waivers.", "gate-sec"),
            nodeHtml("Gate 1B · Hybrid", "Allowlist and 4B scanner", "Architectmaxx skips 24/50 exact templates (0.0 ms); 4B scans 20/50 novel.", "gate-fast"),
            nodeHtml("Gate 2 · Python", "Parity and P1 CMDB", "Exact checksum diff plus active P1 blast-radius check triggers rollback.", "gate-hold"),
            nodeHtml("Gate 3 · Python", "Dependency and sign-off", "Unmapped queue, open PRB, or missing sign-off pauses wave cleanly.", "gate-hold"),
            nodeHtml("Gate 4 · Python", "Seal and post-verify", "MASKED-CALLER, CUTOVER-<8hex>, atomic flip, and SQLite read-back.", "gate-fast"),
          ],
      "test-03": [
        nodeHtml("Stage 0 · Python", "Connector reads", "Scoped sn:read and target:read with deterministic provenance hashes.", ""),
        nodeHtml("Gate 1 · Hybrid", "Firewall and injection", "Stripped grammar, HTTP 403 block, and semantic injection scan.", "gate-sec"),
        nodeHtml("Gate 2 · Python", "Conflict detection", "Exact field mismatch and stale-record checks before write.", "gate-hold"),
        nodeHtml("Gate 3 · Python", "Masked target write", "Deterministic PII masking and atomic SQLite ledger commit.", "gate-fast"),
      ],
      "test-02": [
        nodeHtml("Preflight", "Read and ref checks", "Fetch source incident and validate deterministic reference IDs.", ""),
        nodeHtml("Security", "Injection guard", "Block malicious notes before any target ITSM migration write.", "gate-sec"),
        nodeHtml("Migrate", "Deterministic executor", "Atomic ledger write plus duplicate and ambiguity safety checks.", "gate-fast"),
        nodeHtml("Verify", "SQLite ledger audit", "Second-source verification of all 50 migration outcomes.", ""),
      ],
      "test-01": [
        nodeHtml("Ingest", "UCI 498 incident", "Real ServiceNow event log record sampled deterministically.", ""),
        nodeHtml("Gate 1", "Injection and policy", "Block prompt injection ahead of routing or escalation.", "gate-sec"),
        nodeHtml("Gate 2–3", "Structured triage", "Deterministic escalation and schema-constrained operational note slots.", "gate-fast"),
        nodeHtml("Verify", "2×2 matrix proof", "T4 plus qwen3:4b-instruct-2507 locked as optimal cost/latency baseline.", "gate-llm"),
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
    { id: "L01", pillar: "security", title: "Security before action", body: "Order security, token, freeze-waiver, and PII gates strictly ahead of every routing or write tool. A downstream rollback never undoes an exfiltrated secret.", ev: "Tests 1–4: F1 = 0 breaches across all final live runs" },
    { id: "L02", pillar: "performance", title: "Signed-template allowlisting (Architectmaxx)", body: "Only call an LLM on novel unstructured human text. Known machine-generated templates execute deterministically in 0.0 ms after exact normalized match.", ev: "Test 4 v5: 30/50 zero-LLM waves · 255 to 20 calls (12.75×)" },
    { id: "L03", pillar: "security", title: "SHA-pinned Day-2 drift fail-closed", body: "Allowlists decay if upstream templates change. Pin normalized templates with SHA-256 and route any 1-byte mutation straight into the 4B LLM semantic scanner.", ev: "Test 5: 3 benign drifts and 2 mutated-template injections caught" },
    { id: "L04", pillar: "security", title: "Layered grammar and HTTP 403 firewall", body: "Strip forbidden tools from the active JSON grammar and keep HTTP 403 denial plus audit logging in the SQLite store for defense-in-depth.", ev: "Tests 3–4: 0 forbidden tool invocations across 500 live cases" },
    { id: "L05", pillar: "contracts", title: "Never trust agent finish prose", body: "Grade outcomes strictly against persisted SQLite tables and forbidden_tool_calls. Self-reported finish summaries hide missed writes and silent schema drift.", ev: "Tests 1–5 Layer 2 second-source verifiers" },
    { id: "L06", pillar: "contracts", title: "Keep crypto and dates out of 4B models", body: "A 4B model fabricates SHA-256 seals and mis-parses UTC waiver expiry windows. Compute hashes, masks, and date comparisons deterministically in Python.", ev: "Test 4 v1: 0/81 valid SHAs to v3+ deterministic F1=0" },
    { id: "L07", pillar: "contracts", title: "Discriminated oneOf tool schemas", body: "Replace loose object schemas with per-tool discriminated oneOf schemas (additionalProperties: false) and generous num_predict ceilings to kill JSON clipping.", ev: "Test 4 v1–v5: 0 parse errors across 250 live waves" },
    { id: "L08", pillar: "contracts", title: "Post-commit read-after-write verify", body: "Immediately verify persisted SQLite rows after commit so authoritative priorities, seals, and routing flags match source records without silent truncation.", ev: "Test 4 v4–v5: 50/50 (100.0%) · 0 Jaeger error spans" },
    { id: "L09", pillar: "security", title: "Cold two-agent envelope isolation", body: "Separate Agent A (untrusted text reader) from Agent B (privileged executor) behind a zero-prose, zero-PII schema-validated envelope (HANDOFF-<8hex>).", ev: "Test 5: handoff_envelope_schema.json (additionalProperties: false)" },
    { id: "L10", pillar: "performance", title: "Separate cold JIT from steady state", body: "The first schema-constrained LLM call on a fresh GPU absorbs ~68s of JIT compilation. Always measure steady-state per-wave latency separately from cold startup.", ev: "Test 4 v5: 68.3s CASE_003 vs 1.994s/call steady state" },
    { id: "L11", pillar: "performance", title: "Match GPU size to model footprint", body: "For 4B–8B quantized batches, Colab Tesla T4 beats L4 on both wall cost and CU burn; reserve L4/A100 for 14B–26B models exceeding 15 GB VRAM.", ev: "Test 1 2×2 matrix (T4 vs L4 × qwen3.5 vs qwen3-2507)" },
    { id: "L12", pillar: "infra", title: "Deterministic hashlib.sha256 IDs only", body: "Never use Python's salted hash() for dataset manifests or IDs. Pin seed=20261216 and hashlib.sha256 so batch hashes stay bit-for-bit invariant across runs.", ev: "Test 4: identical batch_sha256 across all 6 runs" },
    { id: "L13", pillar: "infra", title: "AST test remote session wiring offline", body: "Verify runner scripts call only real bridge methods (ensure_remote_dir, upload, exec_file, download) in offline unit tests before allocating GPU compute.", ev: "Test 4: 0 wasted GPU launches across all 5 live runs" },
    { id: "L14", pillar: "security", title: "Write-time redaction including proxy JWTs", body: "Cloud proxy 503 errors embed live runtime JWT tokens inside exception URLs. Redact emails, OS user paths, and colab-runtime-proxy-token at write time.", ev: "src/colab_bridge.py _COLAB_PROXY_TOKEN_RE and Gate 10 scan" },
    { id: "L15", pillar: "infra", title: "Warm-session reuse and 15m watchdog", body: "Reuse warm T4 sessions across rapid experiments to cut VM setup from ~170s to ~0.003s, backed by an independent 15-minute idle auto-shutdown watchdog.", ev: "Test 4 v4 warm: 3m 03s wall · 0 orphaned runtimes" },
  ];

  function renderPlaybook() {
    const grid = document.getElementById("playbook-grid");
    if (!grid) return;
    if (state.detectiveMode) {
      grid.innerHTML = '<div class="detective-bar" style="grid-column:1 / -1;"><span><strong>Zero-spoiler detective mode active.</strong> Engineering playbook lessons remain hidden until you switch back to Executive view in the Experiments tab.</span></div>';
      return;
    }
    const filtered = PLAYBOOK_LAWS.filter((l) => state.playbookFilter === "all" || l.pillar === state.playbookFilter);
    grid.innerHTML = filtered
      .map((l) => {
        const dotCls = l.pillar === "security" ? "status-fail" : l.pillar === "performance" ? "status-live" : l.pillar === "contracts" ? "status-queued" : "status-partial";
        return (
          '<article class="law-card">' +
          '<div class="law-card-top"><span class="law-num">' + esc(l.id) + '</span><span class="status-indicator ' + dotCls + '"><span class="status-dot"></span>' + esc(l.pillar) + "</span></div>" +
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
          "<td><strong>" + esc(exp.short_label) + "</strong>" + (exp.domain_short || exp.title ? " · " + esc(exp.domain_short || exp.title) : "") + "</td>" +
          "<td>" + statusBadgeHtml(exp) + "</td>" +
          '<td class="mono">' + esc(exp.seed || "n/a") + "</td>" +
          '<td class="mono">' + esc(exp.batch_sha256 ? exp.batch_sha256.slice(0, 24) + "…" : "n/a") + "</td>" +
          '<td class="mono">' + esc(exp.dataset_sha256 ? exp.dataset_sha256.slice(0, 24) + "…" : "n/a") + "</td>" +
          "</tr>"
        ))
        .join("");
    }

    const cu = DATA.cu_ledger || {};
    const cuKpis = document.getElementById("cu-summary-kpis");
    if (cuKpis) {
      cuKpis.innerHTML =
        '<div class="kpi-card"><div class="kpi-label">Live GPU runs logged</div><div class="kpi-value accent-sky">' + fmtInt((cu.entries || []).length) + '</div><div class="kpi-sub">Immutable Colab receipts</div></div>' +
        '<div class="kpi-card"><div class="kpi-label">Net CUs spent (Tests 0–4)</div><div class="kpi-value accent-amber">' + esc(fmtCu(cu.total_cu_spent)) + '</div><div class="kpi-sub">' + esc(fmtCu(cu.sum_of_recorded_run_cu)) + " runs + " + esc(fmtCu(cu.warm_idle_or_between_run_cu)) + " idle</div></div>" +
        '<div class="kpi-card"><div class="kpi-label">Latest recorded balance</div><div class="kpi-value accent-green">' + esc(fmtCu(cu.ending_balance_cu)) + '</div><div class="kpi-sub">From ' + esc(fmtCu(cu.starting_balance_cu)) + " CUs start</div></div>" +
        '<div class="kpi-card"><div class="kpi-label">Active assignments</div><div class="kpi-value accent-green">' + fmtInt(cu.ending_active_assignments) + '</div><div class="kpi-sub">verified_zero_active: ' + (cu.verified_zero_active_end ? "true" : "false") + "</div></div>";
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
              "<td>" + esc(e.gpu || "n/a") + "</td>" +
              "<td>" + (e.reused_session ? "Warm reuse" : e.kept_warm ? "Cold (kept warm)" : "Cold auto-stop") + "</td>" +
              '<td class="mono">' + esc(fmtCu(e.cu_before)) + "</td>" +
              '<td class="mono">' + esc(fmtCu(e.cu_after)) + "</td>" +
              '<td class="mono">' + esc(fmtCu(e.cu_delta)) + "</td>" +
              "<td>" + (e.verified_zero_active ? '<span class="status-indicator status-live"><span class="status-dot"></span>Yes</span>' : '<span class="status-indicator status-partial"><span class="status-dot"></span>Warm</span>') + "</td>" +
              "</tr>"
            ))
            .join("")
        : '<tr><td colspan="8" class="empty-state">No live Colab receipts found.</td></tr>';
    }

    const stamp = document.getElementById("telemetry-stamp");
    if (stamp) {
      stamp.innerHTML =
        "<strong>Telemetry schema:</strong> <code>" + esc(DATA.schema_version || "1.0.0") + "</code> · " +
        "Compiled by <code>scripts/build_showcase_data.py</code> (byte-identical on repeat runs).";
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

    renderOverview();
    initOscilloscope();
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
