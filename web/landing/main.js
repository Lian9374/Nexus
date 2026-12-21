const motion = matchMedia("(prefers-reduced-motion: reduce)");
const mobile = matchMedia("(max-width: 680px)");
const finePointer = matchMedia("(hover: hover) and (pointer: fine)");

const root = document.documentElement;
const video = document.querySelector(".bg-video");
const backdrop = document.querySelector(".bg");

/* 1) Video Readiness & file:// Console Link Resolution */
const revealVideo = () => video.classList.add("is-ready");
video.addEventListener("loadeddata", revealVideo, { once: true });
video.addEventListener("canplay", revealVideo, { once: true });
if (video.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA) revealVideo();
setTimeout(revealVideo, 600);

if (location.protocol === "file:") {
  document.querySelectorAll("[data-console]").forEach((link) => {
    link.href = "http://127.0.0.1:8090/";
  });
}

/* 2) Physical Gliding Nav Track */
const nav = document.querySelector(".nav");
const navGlider = document.querySelector(".nav-glider");
const navItems = [...document.querySelectorAll(".nav > [data-nav]")];

function moveNavGlider(target) {
  if (!target || !navGlider || mobile.matches) return;
  const navRect = nav.getBoundingClientRect();
  const itemRect = target.getBoundingClientRect();
  navGlider.style.width = `${itemRect.width}px`;
  navGlider.style.transform = `translate3d(${itemRect.left - navRect.left}px, 0, 0)`;
  navGlider.style.opacity = "1";
}

const activeNavItem = () => nav.querySelector('[aria-current="page"]') || navItems[0];
navItems.forEach((item) => {
  item.addEventListener("pointerenter", () => moveNavGlider(item));
  item.addEventListener("focus", () => moveNavGlider(item));
});
nav.addEventListener("pointerleave", () => moveNavGlider(activeNavItem()));

/* 3) Universal Interactive 3-Mode Execution Lens (Replaces "Trusted by...") */
const MODES = {
  runtime: {
    hud: "AUTONOMOUS_RUNTIME",
    accent: "#10b981",
    accentSoft: "rgba(16, 185, 129, 0.18)",
    accentGlow: "rgba(16, 185, 129, 0.45)",
    line1: "Intelligence",
    line2: "Built For Certainty",
    subhead:
      "Execute autonomous workflows that reason, transact and recover with durable state, semantic idempotency and production-grade control.",
    cli: "npx @nexus/harness init --durable",
    trace: "INTENT_OK → FENCE_EPOCH_04 → WAL_COMMIT · 0 VIOLATIONS",
    stats: [
      { target: 49, decimals: 0, suffix: "ms", label: "Saga Commit P95", detail: "WAL Indexed · Zero Scan", trace: "WAL_NORMAL + COMPOSITE_INDEX · ZERO FULL-TABLE SCAN (32.7ms P50 / 49.2ms P95)" },
      { target: 99.99, decimals: 2, suffix: "%", label: "State Consistency", detail: "Effect Ledger + Fencing", trace: "WRITE-AHEAD EFFECT LEDGER + MONOTONIC OWNERSHIP EPOCH FENCING" },
      { target: 88.5, decimals: 1, suffix: "%", label: "Context Reduction", detail: "Critical State Protected", trace: "CONTEXT COMPACTION (18.6K → 2.1K TOKENS) · 100% UNKNOWN STATE PRESERVED" },
      { target: 100, decimals: 0, suffix: "%", label: "Semantic Idempotency", detail: "Cross-Tool Deduplication", trace: "CANONICAL BUSINESS IDENTITY · 0/9 REPLAN DUPLICATES · 0/3 OVER-DEDUPS" },
    ],
  },
  atomic: {
    hud: "ATOMIC_STATE_ENGINE",
    accent: "#38bdf8",
    accentSoft: "rgba(56, 189, 248, 0.18)",
    accentGlow: "rgba(56, 189, 248, 0.45)",
    line1: "Zero Duplicate",
    line2: "Side Effects Ever",
    subhead:
      "Bind every model tool call to a canonical business identity, monotonic fencing token and write-ahead ledger across distributed databases.",
    cli: "nexus saga execute --fenced-wal --strict",
    trace: "CID_BOUND → LEASE_EPOCH_09 → CAS_VERIFIED · 0.00% DUPLICATES",
    stats: [
      { target: 0.76, decimals: 2, suffix: "ms", label: "Ledger Write P95", detail: "Atomic SQLite WAL Commit", trace: "PAYMENT LEDGER REFUND P95: 3.20ms → 0.76ms (-76.2%)" },
      { target: 10, decimals: 0, suffix: "/10", label: "Concurrency Checks", detail: "Race & CAS Invariants", trace: "10/10 MULTI-WORKER CONTENTION & CAS REGRESSIONS PASSED" },
      { target: 29.1, decimals: 1, suffix: "/s", label: "Saga Throughput", detail: "5-DB Distributed Commit", trace: "DISTRIBUTED 5-DB PRODUCT-EXCHANGE SAGA: 1.98x SPEEDUP" },
      { target: 0, decimals: 0, suffix: "dup", label: "Replan Duplicates", detail: "Across 12 Alias Scenarios", trace: "E02 SEMANTIC IDEMPOTENCY: 0 DUPLICATES & 0 FALSE OVER-DEDUPS" },
    ],
  },
  recovery: {
    hud: "SELF_HEALING_RECOVERY",
    accent: "#f59e0b",
    accentSoft: "rgba(245, 158, 11, 0.18)",
    accentGlow: "rgba(245, 158, 11, 0.45)",
    line1: "Deterministic",
    line2: "Crash Recovery",
    subhead:
      "Reconcile ambiguous network timeouts against provider capabilities—automatically resuming safe sagas while isolating opaque external states.",
    cli: "nexus recover --reconcile --capability-aware",
    trace: "TIMEOUT_UNKNOWN → CAPABILITY_QUERY → FORWARD_RESUME · SAFE",
    stats: [
      { target: 100, decimals: 0, suffix: "%", label: "Safe Auto-Recovery", detail: "Level A & B Providers", trace: "E03 CAPABILITY RECOVERY: 100% RECOVERY ON IDEMPOTENT/QUERYABLE PROVIDERS" },
      { target: 100, decimals: 0, suffix: "%", label: "Opaque Escalation", detail: "NOT_FOUND != NO_EFFECT", trace: "LEVEL C/D OPAQUE TIMEOUTS SAFELY ESCALATED WITHOUT BLIND RETRY" },
      { target: 7, decimals: 0, suffix: "/7", label: "Saga Fault Matrix", detail: "Forward & Backward Comp", trace: "E05 SAGA MATRIX: FORWARD RESUME, ROLLBACK & EPOCH TAKEOVER PASSED" },
      { target: 450, decimals: 0, suffix: "/s", label: "Worker Claim Rate", detail: "Fenced Lease Queue", trace: "PERSISTENT AUTOMATION JOB QUEUE: 450.5 CLAIMS/SEC WITH LEASE FENCING" },
    ],
  },
};

const GLYPHS = "ABCDEFGHJKLMNPQRSTUVWXYZ0123456789::..//";
const scrambleTimers = new Map();

function scrambleText(el, targetText, duration = 360) {
  if (motion.matches) {
    el.textContent = targetText;
    return;
  }
  cancelAnimationFrame(scrambleTimers.get(el) || 0);
  const start = performance.now();
  const len = Math.max(el.textContent.length, targetText.length);

  function frame(now) {
    const progress = Math.min((now - start) / duration, 1);
    const settledCount = Math.floor(progress * targetText.length);
    let out = "";
    for (let i = 0; i < len; i++) {
      const ch = targetText[i] || "";
      if (i < settledCount) {
        out += ch;
      } else if (i < targetText.length) {
        out += ch === " " ? " " : GLYPHS[(i + Math.floor(now / 28)) % GLYPHS.length];
      }
    }
    el.textContent = out;
    if (progress < 1) {
      scrambleTimers.set(el, requestAnimationFrame(frame));
    } else {
      el.textContent = targetText;
    }
  }
  scrambleTimers.set(el, requestAnimationFrame(frame));
}

/* Counter Tween Engine */
const statButtons = [...document.querySelectorAll(".stat")];
const counterFrames = new Map();

function tweenCounter(counterEl, toValue, decimals, duration = 900, delay = 0) {
  cancelAnimationFrame(counterFrames.get(counterEl) || 0);
  if (motion.matches) {
    counterEl.textContent = Number(toValue).toFixed(decimals);
    return;
  }
  const fromValue = parseFloat(counterEl.textContent) || 0;
  const startAt = performance.now() + delay;

  function step(now) {
    if (now < startAt) {
      counterFrames.set(counterEl, requestAnimationFrame(step));
      return;
    }
    const p = Math.min((now - startAt) / duration, 1);
    const eased = 1 - (1 - p) ** 3;
    const val = fromValue + (toValue - fromValue) * eased;
    counterEl.textContent = val.toFixed(decimals);
    if (p < 1) {
      counterFrames.set(counterEl, requestAnimationFrame(step));
    }
  }
  counterFrames.set(counterEl, requestAnimationFrame(step));
}

/* Initial Counter Boot */
statButtons.forEach((btn, idx) => {
  const c = btn.querySelector(".counter");
  const target = Number(c.dataset.target);
  const dec = Number(c.dataset.decimals);
  c.textContent = (0).toFixed(dec);
  tweenCounter(c, target, dec, 1300 + idx * 80, 320 + idx * 80);
});

const modeTabs = [...document.querySelectorAll(".mode-tab")];
const modeGlider = document.querySelector(".mode-glider");
const modeConsole = document.querySelector(".mode-console");
const line1El = document.getElementById("headline-line-1");
const line2El = document.getElementById("headline-line-2");
const subheadEl = document.getElementById("hero-subhead");
const cliBtn = document.getElementById("cli-copy-btn");
const cliCode = document.getElementById("cli-code-text");
const hudReadout = document.getElementById("hud-mode-readout");
const traceEl = document.getElementById("telemetry-trace");
let currentMode = "runtime";

function updateModeGlider() {
  const activeTab = modeConsole.querySelector('[aria-selected="true"]');
  if (!activeTab || !modeGlider) return;
  const parentRect = modeConsole.getBoundingClientRect();
  const tabRect = activeTab.getBoundingClientRect();
  modeGlider.style.width = `${tabRect.width}px`;
  modeGlider.style.transform = `translate3d(${tabRect.left - parentRect.left}px, 0, 0)`;
}

function setMode(modeKey, { animate = true } = {}) {
  const cfg = MODES[modeKey];
  if (!cfg) return;
  currentMode = modeKey;

  modeTabs.forEach((tab) => {
    tab.setAttribute("aria-selected", String(tab.dataset.mode === modeKey));
  });
  updateModeGlider();

  root.style.setProperty("--accent", cfg.accent);
  root.style.setProperty("--accent-soft", cfg.accentSoft);
  root.style.setProperty("--accent-glow", cfg.accentGlow);
  hudReadout.textContent = cfg.hud;

  if (animate) {
    scrambleText(line1El, cfg.line1, 340);
    scrambleText(line2El, cfg.line2, 420);
    subheadEl.classList.add("is-switching");
    setTimeout(() => {
      subheadEl.textContent = cfg.subhead;
      subheadEl.classList.remove("is-switching");
    }, 130);
  } else {
    line1El.textContent = cfg.line1;
    line2El.textContent = cfg.line2;
    subheadEl.textContent = cfg.subhead;
  }

  cliBtn.dataset.copy = cfg.cli;
  cliCode.textContent = cfg.cli;
  traceEl.textContent = cfg.trace;

  cfg.stats.forEach((s, idx) => {
    const btn = statButtons[idx];
    if (!btn) return;
    btn.setAttribute("aria-pressed", "false");
    btn.dataset.trace = s.trace;
    const c = btn.querySelector(".counter");
    c.dataset.target = String(s.target);
    c.dataset.decimals = String(s.decimals);
    btn.querySelector(".stat-suffix").textContent = s.suffix;
    btn.querySelector(".stat-label").textContent = s.label;
    btn.querySelector(".stat-detail").textContent = s.detail;
    tweenCounter(c, s.target, s.decimals, animate ? 780 : 0, idx * 45);
  });
}

modeTabs.forEach((tab) => {
  tab.addEventListener("click", () => setMode(tab.dataset.mode));
});

/* Replay Counters & Interactive Telemetry Selection */
document.getElementById("replay-stats-btn").addEventListener("click", () => {
  statButtons.forEach((btn, idx) => {
    const c = btn.querySelector(".counter");
    const target = Number(c.dataset.target);
    const dec = Number(c.dataset.decimals);
    c.textContent = (0).toFixed(dec);
    tweenCounter(c, target, dec, 950, idx * 60);
  });
});

statButtons.forEach((btn) => {
  btn.addEventListener("pointerenter", () => {
    if (btn.dataset.trace) traceEl.textContent = btn.dataset.trace;
  });
  btn.addEventListener("click", () => {
    const next = btn.getAttribute("aria-pressed") !== "true";
    statButtons.forEach((b) => b.setAttribute("aria-pressed", String(b === btn && next)));
    traceEl.textContent = next && btn.dataset.trace ? btn.dataset.trace : MODES[currentMode].trace;
  });
});

document.getElementById("telemetry-dock").addEventListener("pointerleave", () => {
  const locked = statButtons.find((b) => b.getAttribute("aria-pressed") === "true");
  traceEl.textContent = locked ? locked.dataset.trace : MODES[currentMode].trace;
});

/* 4) One-Click CLI Copy Capsule */
const cliBadge = document.getElementById("cli-copy-badge");
let copyResetTimer = 0;

cliBtn.addEventListener("click", async () => {
  const text = cliBtn.dataset.copy || "";
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
  }
  clearTimeout(copyResetTimer);
  cliBtn.classList.add("is-copied");
  cliBadge.textContent = "✓ Copied";
  traceEl.textContent = `CLIPBOARD // COPIED "${text}"`;
  copyResetTimer = setTimeout(() => {
    cliBtn.classList.remove("is-copied");
    cliBadge.textContent = "Copy";
  }, 1800);
});

/* 5) Interactive ⌘K Fault & Pipeline Simulator Modal */
const paletteModal = document.getElementById("palette-modal");
const simLog = document.getElementById("sim-log");
const simRunBtn = document.getElementById("sim-run-btn");
const scenarioBtns = [...document.querySelectorAll(".scenario-btn")];
const pipeNodes = [...document.querySelectorAll(".pipe-node")];
let activeScenario = "timeout";
let simTimers = [];

const SCENARIOS = {
  timeout: [
    { step: 0, cls: "is-running", state: "DISPATCHED", log: "[00ms] execute_refund(ORD-1024, 29900) dispatched by Commerce Agent..." },
    { step: 1, cls: "is-verified", state: "CID:OBL-1", log: "[04ms] Bound to Canonical Business Identity cid:T1:ORD-1024:ITEM-1:OBL-1." },
    { step: 2, cls: "is-warn", state: "TIMEOUT!", log: "[42ms] External provider response lost! Effect marked UNKNOWN in WAL (no blind retry)." },
    { step: 3, cls: "is-verified", state: "RECONCILED", log: "[68ms] Capability-aware query confirmed external commit → finalized with 0 duplicate charges." },
  ],
  replan: [
    { step: 0, cls: "is-running", state: "ALIAS_CALL", log: "[00ms] Agent replanned and switched tool to refund_order_v2 with a brand-new call_id..." },
    { step: 1, cls: "is-verified", state: "MATCH_CID", log: "[02ms] Intent Resolver normalized parameters → matched existing cid:T1:ORD-1024:ITEM-1:OBL-1!" },
    { step: 2, cls: "is-verified", state: "DEDUP_HIT", log: "[03ms] Fenced Effect Ledger intercepted duplicate write before hitting payment provider." },
    { step: 3, cls: "is-verified", state: "0_DUP_EFFECT", log: "[04ms] Returned cached authoritative receipt payref-9f31a · 0.0% duplicate side effects." },
  ],
  race: [
    { step: 0, cls: "is-running", state: "5_WORKERS", log: "[00ms] 5 parallel subagents racing to reserve last 2 units of SKU-LIMITED..." },
    { step: 1, cls: "is-verified", state: "EPOCH_08", log: "[05ms] Stale worker (epoch 7) rejected by monotonic fencing check in SagaStore." },
    { step: 2, cls: "is-verified", state: "CAS_LOCKED", log: "[11ms] Atomic SQLite WAL reservation allocated 2/2 units; 3 excess claims cleanly rejected." },
    { step: 3, cls: "is-verified", state: "INVARIANT_OK", log: "[14ms] Independent Business Oracle verified available=0, reserved=2, violations=0." },
  ],
};

function clearSimTimers() {
  simTimers.forEach(clearTimeout);
  simTimers = [];
}

function runScenarioSimulation(key) {
  clearSimTimers();
  const steps = SCENARIOS[key] || SCENARIOS.timeout;
  pipeNodes.forEach((node, i) => {
    node.classList.remove("is-running", "is-verified", "is-warn");
    document.getElementById(`pipe-state-${i}`).textContent = "PENDING";
  });

  steps.forEach((item, idx) => {
    const delay = motion.matches ? 0 : idx * 340;
    simTimers.push(
      setTimeout(() => {
        const node = pipeNodes[item.step];
        node.classList.remove("is-running", "is-verified", "is-warn");
        node.classList.add(item.cls);
        document.getElementById(`pipe-state-${item.step}`).textContent = item.state;
        simLog.textContent = item.log;
      }, delay)
    );
  });
}

function openPalette() {
  if (!drawer.hidden) closeMenu({ immediate: true });
  paletteModal.hidden = false;
  runScenarioSimulation(activeScenario);
  simRunBtn.focus({ preventScroll: true });
}

function closePalette() {
  clearSimTimers();
  paletteModal.hidden = true;
}

document.querySelectorAll("[data-open-palette]").forEach((btn) => {
  btn.addEventListener("click", () => openPalette());
});
document.querySelectorAll("[data-close-palette]").forEach((btn) => {
  btn.addEventListener("click", () => closePalette());
});
scenarioBtns.forEach((btn) => {
  btn.addEventListener("click", () => {
    activeScenario = btn.dataset.scenario;
    scenarioBtns.forEach((b) => b.classList.toggle("is-active", b === btn));
    runScenarioSimulation(activeScenario);
  });
});
simRunBtn.addEventListener("click", () => runScenarioSimulation(activeScenario));

/* Global Keyboard Shortcuts (⌘K / Ctrl+K, 1/2/3 Modes, Escape) */
document.addEventListener("keydown", (event) => {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    if (paletteModal.hidden) openPalette();
    else closePalette();
    return;
  }
  if (event.key === "Escape" && !paletteModal.hidden) {
    event.preventDefault();
    closePalette();
    return;
  }
  if (paletteModal.hidden && drawer.hidden && !event.metaKey && !event.ctrlKey && !event.altKey) {
    if (event.key === "1") setMode("runtime");
    else if (event.key === "2") setMode("atomic");
    else if (event.key === "3") setMode("recovery");
  }
});

/* 6) Mobile Navigation Sheet */
const burger = document.querySelector(".burger");
const drawer = document.querySelector(".drawer");

function openMenu() {
  drawer.hidden = false;
  burger.setAttribute("aria-expanded", "true");
}
function closeMenu() {
  drawer.hidden = true;
  burger.setAttribute("aria-expanded", "false");
}
burger.addEventListener("click", () => {
  if (burger.getAttribute("aria-expanded") === "true") closeMenu();
  else openMenu();
});
drawer.querySelector(".overlay").addEventListener("click", closeMenu);
drawer.querySelectorAll("a, button").forEach((el) => el.addEventListener("click", closeMenu));
mobile.addEventListener("change", (e) => {
  if (!e.matches && !drawer.hidden) closeMenu();
  requestAnimationFrame(() => {
    moveNavGlider(activeNavItem());
    updateModeGlider();
  });
});

/* 7) Pointer Physics: Magnetic Pull + Individual Spotlight + Shared Dock Spotlight */
const telemetryDock = document.getElementById("telemetry-dock");
const pointerEffects = [...document.querySelectorAll(".magnetic, .spotlight")].map((element) => ({
  element,
  x: 0,
  y: 0,
  max: Number(element.dataset.pull || 0),
}));
const cursor = { x: 0, y: 0, active: false };
let pointerFrame = 0;

function updatePointer() {
  pointerFrame = 0;
  if (motion.matches || !finePointer.matches) return;

  backdrop.style.setProperty("--mx", cursor.active ? `${(cursor.x / window.innerWidth) * 100}%` : "50%");
  backdrop.style.setProperty("--my", cursor.active ? `${(cursor.y / window.innerHeight) * 100}%` : "46%");

  if (telemetryDock && cursor.active) {
    const dRect = telemetryDock.getBoundingClientRect();
    telemetryDock.style.setProperty("--dx", `${cursor.x - dRect.left}px`);
    telemetryDock.style.setProperty("--dy", `${cursor.y - dRect.top}px`);
  }

  let settling = false;
  for (const effect of pointerEffects) {
    const box = effect.element.getBoundingClientRect();
    const hovered = cursor.active && effect.element.matches(":hover");
    const localX = cursor.x - box.left;
    const localY = cursor.y - box.top;

    if (effect.element.classList.contains("spotlight") && hovered) {
      effect.element.style.setProperty("--px", `${localX}px`);
      effect.element.style.setProperty("--py", `${localY}px`);
    }
    if (!effect.max) continue;

    const centeredX = localX - box.width / 2 + effect.x;
    const centeredY = localY - box.height / 2 + effect.y;
    const goalX = hovered ? Math.max(-effect.max, Math.min(effect.max, centeredX * 0.14)) : 0;
    const goalY = hovered ? Math.max(-effect.max, Math.min(effect.max, centeredY * 0.14)) : 0;
    effect.x += (goalX - effect.x) * 0.22;
    effect.y += (goalY - effect.y) * 0.22;
    settling ||= Math.abs(goalX - effect.x) + Math.abs(goalY - effect.y) > 0.025;
    effect.element.style.setProperty("--pull-x", `${effect.x.toFixed(3)}px`);
    effect.element.style.setProperty("--pull-y", `${effect.y.toFixed(3)}px`);
  }
  if (settling) pointerFrame = requestAnimationFrame(updatePointer);
}

function queuePointer() {
  if (!pointerFrame && !motion.matches && finePointer.matches) {
    pointerFrame = requestAnimationFrame(updatePointer);
  }
}

window.addEventListener(
  "pointermove",
  (event) => {
    cursor.x = event.clientX;
    cursor.y = event.clientY;
    cursor.active = event.pointerType === "mouse";
    queuePointer();
  },
  { passive: true }
);
document.documentElement.addEventListener("pointerleave", () => {
  cursor.active = false;
  queuePointer();
});
window.addEventListener("resize", () => {
  moveNavGlider(activeNavItem());
  updateModeGlider();
});

/* Initial Layout Sync */
requestAnimationFrame(() => {
  moveNavGlider(activeNavItem());
  updateModeGlider();
});
if (document.fonts && document.fonts.ready) {
  document.fonts.ready.then(() => {
    moveNavGlider(activeNavItem());
    updateModeGlider();
  });
}
