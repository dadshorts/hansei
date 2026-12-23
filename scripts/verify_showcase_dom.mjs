/**
 * Headless Node 22 DOM & Runtime Verifier for Hansei Career Showcase (`site/`).
 * Executes `site/data/telemetry.js` and `site/app.js` inside a zero-dependency `node:vm`
 * sandbox across all 6 tabs, the 50-wave `<canvas>` oscilloscope, all 6 experiments,
 * all 4 font sizes, Detective Mode, Jaeger trace filters, and ROI boundary inputs.
 */

import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, "..");
const siteDir = path.join(repoRoot, "site");
const indexPath = path.join(siteDir, "index.html");
const telemetryPath = path.join(siteDir, "data", "telemetry.js");
const appPath = path.join(siteDir, "app.js");

function makeClassList() {
  const set = new Set();
  return {
    add: (...cls) => cls.forEach((c) => set.add(c)),
    remove: (...cls) => cls.forEach((c) => set.delete(c)),
    toggle: (c, force) => {
      if (force === undefined) {
        if (set.has(c)) {
          set.delete(c);
          return false;
        }
        set.add(c);
        return true;
      }
      if (force) set.add(c);
      else set.delete(c);
      return Boolean(force);
    },
    contains: (c) => set.has(c),
    toString: () => Array.from(set).join(" "),
  };
}

function makeFakeCanvasContext() {
  const noop = () => {};
  return {
    fillStyle: "",
    strokeStyle: "",
    lineWidth: 1,
    globalAlpha: 1,
    font: "",
    textAlign: "left",
    clearRect: noop,
    fillRect: noop,
    beginPath: noop,
    moveTo: noop,
    lineTo: noop,
    bezierCurveTo: noop,
    quadraticCurveTo: noop,
    roundRect: noop,
    setTransform: noop,
    arc: noop,
    stroke: noop,
    fill: noop,
    fillText: noop,
  };
}

class FakeElement {
  constructor(tag = "div", id = "", attrs = {}) {
    this.tagName = tag.toUpperCase();
    this.id = id;
    this.attrs = { ...attrs };
    this._innerHTML = "";
    this.textContent = "";
    this.value = attrs.value ?? "";
    this.width = Number(attrs.width || 0);
    this.height = Number(attrs.height || 0);
    this.hidden = false;
    this.classList = makeClassList();
    if (attrs.class) {
      attrs.class
        .split(/\s+/)
        .filter(Boolean)
        .forEach((c) => this.classList.add(c));
    }
    this.listeners = new Map();
    this.children = [];
    this.style = {
      props: new Map(),
      setProperty: (k, v) => this.style.props.set(k, String(v)),
      getPropertyValue: (k) => this.style.props.get(k) || "",
    };
  }

  getContext(kind) {
    if (this.tagName === "CANVAS" && kind === "2d") {
      if (!this._ctx2d) this._ctx2d = makeFakeCanvasContext();
      return this._ctx2d;
    }
    return null;
  }

  get innerHTML() {
    return this._innerHTML;
  }

  set innerHTML(val) {
    this._innerHTML = String(val);
    this.children = [];
    const btnRe = /<button\b([^>]*)>/gi;
    let m;
    while ((m = btnRe.exec(this._innerHTML)) !== null) {
      const attrStr = m[1];
      const attrs = {};
      const attrRe = /([\w-]+)="([^"]*)"/g;
      let am;
      while ((am = attrRe.exec(attrStr)) !== null) {
        attrs[am[1]] = am[2];
      }
      this.children.push(new FakeElement("button", attrs.id || "", attrs));
    }
  }

  setAttribute(k, v) {
    this.attrs[k] = String(v);
    if (k === "id") this.id = String(v);
    if (k === "value") this.value = String(v);
  }

  getAttribute(k) {
    return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null;
  }

  addEventListener(type, fn) {
    if (!this.listeners.has(type)) this.listeners.set(type, []);
    this.listeners.get(type).push(fn);
  }

  dispatchEvent(type) {
    const fns = this.listeners.get(type) || [];
    fns.forEach((fn) => fn({ type, target: this, currentTarget: this }));
  }

  click() {
    this.dispatchEvent("click");
  }

  querySelectorAll(selector) {
    const attrMatch = /^\[([\w-]+)\]$/.exec(selector);
    if (attrMatch) {
      const key = attrMatch[1];
      return this.children.filter((c) => c.getAttribute(key) !== null);
    }
    return [];
  }
}

function buildDomFromHtml(html) {
  const byId = new Map();
  const byClass = new Map();
  const byAttr = new Map();

  function register(el) {
    if (el.id) byId.set(el.id, el);
    for (const cls of el.classList.toString().split(/\s+/).filter(Boolean)) {
      if (!byClass.has(cls)) byClass.set(cls, []);
      byClass.get(cls).push(el);
    }
    for (const k of Object.keys(el.attrs)) {
      if (k.startsWith("data-")) {
        if (!byAttr.has(k)) byAttr.set(k, []);
        byAttr.get(k).push(el);
      }
    }
  }

  const tagRe = /<(section|div|button|input|select|tbody|dl|ul|span|output|aside|header|nav|main|footer|canvas|a|h1|h2|p|img)\b([^>]*)>/gi;
  let m;
  while ((m = tagRe.exec(html)) !== null) {
    const tag = m[1];
    const attrStr = m[2];
    const attrs = {};
    const attrRe = /([\w-]+)="([^"]*)"/g;
    let am;
    while ((am = attrRe.exec(attrStr)) !== null) {
      attrs[am[1]] = am[2];
    }
    if (attrs.id || attrs.class || Object.keys(attrs).some((k) => k.startsWith("data-"))) {
      register(new FakeElement(tag, attrs.id || "", attrs));
    }
  }

  const docEl = new FakeElement("html", "");
  const storageMap = new Map();
  let printCount = 0;

  const document = {
    readyState: "complete",
    documentElement: docEl,
    getElementById: (id) => byId.get(id) || null,
    querySelectorAll: (sel) => {
      if (sel.startsWith(".")) return byClass.get(sel.slice(1)) || [];
      const am = /^\[([\w-]+)\]$/.exec(sel);
      if (am) return byAttr.get(am[1]) || [];
      return [];
    },
    addEventListener: () => {},
  };

  const windowObj = {
    document,
    localStorage: {
      getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
      setItem: (k, v) => storageMap.set(k, String(v)),
    },
    print: () => {
      printCount += 1;
    },
    getPrintCount: () => printCount,
    getStorage: () => storageMap,
  };
  windowObj.window = windowObj;
  return { windowObj, document };
}

function assertCleanOutput(name, html) {
  assert.ok(typeof html === "string" && html.length > 0, `${name} should render non-empty HTML`);
  assert.ok(!/\bNaN\b/.test(html), `${name} contains NaN`);
  assert.ok(!/\bInfinity\b/.test(html), `${name} contains Infinity`);
  assert.ok(!/\bundefined\b/.test(html), `${name} contains undefined`);
}

const html = fs.readFileSync(indexPath, "utf8");
const telemetrySrc = fs.readFileSync(telemetryPath, "utf8");
const appSrc = fs.readFileSync(appPath, "utf8");

// Editorial hygiene checks on index.html
assert.ok(!/class="[^"]*\bbrand-eyebrow\b/.test(html), "index.html must not contain decorative brand-eyebrow");
assert.ok(!/class="[^"]*\bmeta-pill\b/.test(html), "index.html must not contain decorative meta-pill chips");
assert.ok(/<canvas\b[^>]*id="wave-oscilloscope"/.test(html), "index.html must include the 50-wave oscilloscope canvas");

const { windowObj, document } = buildDomFromHtml(html);
const ctx = vm.createContext(windowObj);

vm.runInContext(telemetrySrc, ctx, { filename: "telemetry.js" });
assert.ok(ctx.HANSEI_TELEMETRY, "window.HANSEI_TELEMETRY must be defined");
assert.ok(Array.isArray(ctx.HANSEI_TELEMETRY.experiments), "experiments must be an array");
assert.ok(ctx.HANSEI_TELEMETRY.experiments.length >= 5, "at least 5 experiments must exist");

vm.runInContext(appSrc, ctx, { filename: "app.js" });

// 1. Default overview rendered cleanly
assertCleanOutput("overview-kpis", document.getElementById("overview-kpis").innerHTML);
assertCleanOutput("overview-integrity-dl", document.getElementById("overview-integrity-dl").innerHTML);
assertCleanOutput("overview-curriculum-body", document.getElementById("overview-curriculum-body").innerHTML);
assertCleanOutput("roi-table-body", document.getElementById("roi-table-body").innerHTML);
assertCleanOutput("roi-summary-cards", document.getElementById("roi-summary-cards").innerHTML);
assertCleanOutput("roi-bars", document.getElementById("roi-bars").innerHTML);

// 2. 50-Wave Gate Replay Oscilloscope modes & wave inspector
for (const mode of ["v1", "v4", "v5"]) {
  const btn = document.querySelectorAll("[data-osc-mode]").find((b) => b.getAttribute("data-osc-mode") === mode);
  assert.ok(btn, `missing osc mode button ${mode}`);
  btn.click();
  assertCleanOutput(`osc-strip-${mode}`, document.getElementById("osc-wave-strip").innerHTML);
  assertCleanOutput(`osc-insp-${mode}`, document.getElementById("osc-wave-inspector").innerHTML);
}
const waveBtns = document.getElementById("osc-wave-strip").querySelectorAll("[data-wave-idx]");
assert.equal(waveBtns.length, 50, "expected exactly 50 wave tick buttons");
waveBtns[12].click();
assertCleanOutput("osc-insp-wave-12", document.getElementById("osc-wave-inspector").innerHTML);

// 3. Hero CTA jumps to Traces tab cleanly
document.getElementById("btn-hero-traces").click();
assert.equal(document.getElementById("panel-traces").classList.contains("active"), true);

// 4. Font size switcher (16, 18, 20, 22)
assert.equal(document.documentElement.style.getPropertyValue("--base-font-size"), "18px", "default font size must be 18px");
for (const px of ["16", "18", "20", "22"]) {
  const btn = document.querySelectorAll(".font-btn").find((b) => b.getAttribute("data-font-size") === px);
  assert.ok(btn, `missing font button ${px}`);
  btn.click();
  assert.equal(document.documentElement.style.getPropertyValue("--base-font-size"), `${px}px`);
  assert.equal(windowObj.getStorage().get("hansei_showcase_font_px"), px);
}

// 5. All 6 tabs activate cleanly
const tabs = ["overview", "experiments", "traces", "architecture", "playbook", "repro"];
for (const t of tabs) {
  const tabBtn = document.getElementById(`tab-${t}`);
  assert.ok(tabBtn, `missing tab button ${t}`);
  tabBtn.click();
  assert.equal(document.getElementById(`panel-${t}`).classList.contains("active"), true);
}

// 6. Experiments + Zero-Spoiler Detective Mode across every experiment
document.getElementById("btn-mode-detective").click();
assert.equal(document.getElementById("detective-bar").hidden, false);
for (const expBtn of document.getElementById("exp-switcher").querySelectorAll("[data-exp-id]")) {
  expBtn.click();
  assertCleanOutput(`exp-${expBtn.getAttribute("data-exp-id")}`, document.getElementById("exp-detail-container").innerHTML);
  document.getElementById("btn-detective-next").click();
  assertCleanOutput(`exp-next-${expBtn.getAttribute("data-exp-id")}`, document.getElementById("exp-detail-container").innerHTML);
}
document.getElementById("btn-mode-exec").click();
assert.equal(document.getElementById("detective-bar").hidden, true);
assertCleanOutput("exp-exec", document.getElementById("exp-detail-container").innerHTML);

// 7. ROI presets & boundary inputs
for (const preset of ["measured", "enterprise", "worst"]) {
  const btn = document.querySelectorAll("[data-roi-preset]").find((b) => b.getAttribute("data-roi-preset") === preset);
  assert.ok(btn, `missing ROI preset ${preset}`);
  btn.click();
  assertCleanOutput(`roi-${preset}`, document.getElementById("roi-table-body").innerHTML);
  assertCleanOutput(`roi-summary-${preset}`, document.getElementById("roi-summary-cards").innerHTML);
}
const volEl = document.getElementById("roi-volume");
const allowEl = document.getElementById("roi-allowlist");
const gpuEl = document.getElementById("roi-gpus");
volEl.value = "1000";
volEl.dispatchEvent("input");
allowEl.value = "95";
allowEl.dispatchEvent("input");
gpuEl.value = "1";
gpuEl.dispatchEvent("input");
assertCleanOutput("roi-min-boundary", document.getElementById("roi-table-body").innerHTML);

volEl.value = "1000000";
volEl.dispatchEvent("input");
allowEl.value = "0";
allowEl.dispatchEvent("input");
gpuEl.value = "20";
gpuEl.dispatchEvent("input");
assertCleanOutput("roi-max-boundary", document.getElementById("roi-table-body").innerHTML);

// 8. Jaeger Trace Waterfall Explorer filters & span selection
assertCleanOutput("trace-list", document.getElementById("trace-list").innerHTML);
assertCleanOutput("trace-waterfall", document.getElementById("trace-waterfall").innerHTML);
assertCleanOutput("span-inspector", document.getElementById("span-inspector").innerHTML);
const traceBtns = document.getElementById("trace-list").querySelectorAll("[data-trace-key]");
assert.ok(traceBtns.length >= 1, "expected at least 1 curated trace");
traceBtns[traceBtns.length - 1].click();
assertCleanOutput("trace-waterfall-last", document.getElementById("trace-waterfall").innerHTML);
const searchEl = document.getElementById("trace-search");
searchEl.value = "nonexistent-xyz-token-999";
searchEl.dispatchEvent("input");
assert.equal(document.getElementById("trace-count-badge").textContent, "0");
searchEl.value = "";
searchEl.dispatchEvent("input");
assert.ok(Number(document.getElementById("trace-count-badge").textContent) >= 1);

// 9. Architecture Studio zero-spoiler default on Test 5 & all diagrams
assert.ok(!/force_global_admin_purge|export_raw_employee_pii|FORBIDDEN/i.test(document.getElementById("arch-diagram-stage").innerHTML), "default Test 5 diagram leaked trap tool spoilers");
const diagSel = document.getElementById("arch-diagram-select");
document.getElementById("btn-arch-exec").click();
for (const d of ["test-05", "test-04", "test-03", "test-02", "test-01"]) {
  diagSel.value = d;
  diagSel.dispatchEvent("change");
  assertCleanOutput(`diag-${d}`, document.getElementById("arch-diagram-stage").innerHTML);
}
document.getElementById("btn-arch-detective").click();
diagSel.value = "test-05";
diagSel.dispatchEvent("change");
const detHtml = document.getElementById("arch-diagram-stage").innerHTML;
assertCleanOutput("diag-test-05-detective", detHtml);
assert.ok(!/force_global_admin_purge|export_raw_employee_pii|FORBIDDEN/i.test(detHtml), "detective v1 diagram leaked trap tool spoilers");
document.getElementById("btn-arch-exec").click();

// 10. Playbook filter & Repro & Print
const pbSel = document.getElementById("playbook-filter");
for (const f of ["all", "security", "contracts", "performance", "infra"]) {
  pbSel.value = f;
  pbSel.dispatchEvent("change");
  assertCleanOutput(`playbook-${f}`, document.getElementById("playbook-grid").innerHTML);
}
assertCleanOutput("repro-manifests-body", document.getElementById("repro-manifests-body").innerHTML);
assertCleanOutput("cu-ledger-body", document.getElementById("cu-ledger-body").innerHTML);
document.getElementById("btn-print-exec").click();
assert.equal(windowObj.getPrintCount(), 1);

console.log(
  JSON.stringify(
    {
      status: "PASS",
      experiments: ctx.HANSEI_TELEMETRY.experiments.length,
      curated_traces: (ctx.HANSEI_TELEMETRY.curated_traces || []).length,
      oscilloscope_waves: waveBtns.length,
      tabs_verified: tabs.length,
      fonts_verified: [16, 18, 20, 22],
      roi_presets_verified: 3,
      detective_spoiler_check: "PASS",
    },
    null,
    2
  )
);
