/* Nexus Platform v1.0 — 中文优先、支持中英实时切换的 640px 智能体工作台 */

const I18N = {
  zh: {
    workspace_label: "企业业务工作台 (Business Workspace)",
    control_label: "开发者控制平面",
    hl_1: "NEXUS 智能工作台",
    default_prompt: "请帮我核查订单 ORD-1024 的换货资格、白耳机库存及待审批提案。",
    nav_commerce: "审批",
    nav_automation: "自动化",
    nav_sagas: "Saga 账本",
    nav_readiness: "评测",
    new_session: "新对话",
    back_cover: "返回",
    clear_chat: "重置",
    plugins_btn: "技能",
    mount_title: "智能体与挂载技能",
    all_extensions: "安全钩子与扩展 →",
    active_agent: "主控智能体",
    domain_skills: "领域技能",
    st_1_title: "ORD-1024 换货核查",
    st_1_desc: "查实付、白耳机库存与提案",
    st_1_prompt: "请核查订单 ORD-1024 的实付金额、白耳机库存以及待审批换货提案。",
    st_2_title: "ORD-2048 取消核查",
    st_2_desc: "核验发货状态与退款安全",
    st_2_prompt: "请核查订单 ORD-2048 的发货状态、取消资格以及退款安全边界。",
    st_3_title: "全局订单与库存盘点",
    st_3_desc: "汇总订单、库存与 Saga",
    st_3_prompt: "请汇总当前所有订单、商品库存、待审批提案以及进行中的 Saga 状态。",
    tab_plugins: "技能",
    tab_commerce: "审批",
    tab_automation: "自动化",
    tab_sagas: "Saga",
    tab_readiness: "评测",
    approve_exec: "批准并执行 Saga",
    reject: "驳回",
    inspect: "详情",
    enable: "启用",
    pause: "暂停",
    run_now: "立即运行",
    reconcile: "核对恢复",
    locked_core: "核心锁定",
    mounted_ok: "已挂载 ✓",
    mount_add: "挂载 +",
    ask_agent: "让 Agent 核查 →",
    metrics_btn: "指标详情",
    disable_btn: "停用",
    proposal_word: "提案",
    order_word: "订单",
    refund_word: "预计退款",
    paid_word: "实付",
    addr_word: "收货地址（已脱敏）",
    sec_skills: "领域技能",
    sec_hooks: "生命周期安全钩子",
    sec_approvals: "复合业务 Saga 待审批提案",
    sec_orders: "订单列表（PII 地址脱敏）",
    sec_automations: "定时与事件监控自动化",
    sec_jobs: "持久化防重任务队列",
    sec_sagas: "分布式 Saga 执行账本",
    sec_inventory: "独立库存与退款账本",
    sec_benchmarks: "NexusBench 正式评测实验",
    sec_readiness: "系统模块就绪度矩阵",
    empty_proposals: "暂无业务提案。",
    empty_jobs: "尚未触发自动化任务作业。",
    empty_sagas: "尚未执行 Saga。请在「审批」中批准提案以触发跨 5 库分布式执行。",
    empty_exps: "未发现持久化评测实验记录。",
    json_modal_default: "结构化数据检视",
    exp_modal_prefix: "评测实验：",
  },
  en: {
    workspace_label: "Business Workspace",
    control_label: "Developer Control Plane",
    hl_1: "Nexus Studio",
    default_prompt: "Investigate ORD-1024 exchange eligibility, stock, and pending proposals.",
    nav_commerce: "Approvals",
    nav_automation: "Automations",
    nav_sagas: "Sagas",
    nav_readiness: "Benchmarks",
    new_session: "New Chat",
    back_cover: "Back",
    clear_chat: "Reset",
    plugins_btn: "Skills",
    mount_title: "Agent & Mounted Skills",
    all_extensions: "Hooks & Extensions →",
    active_agent: "Supervisor",
    domain_skills: "Skills",
    st_1_title: "ORD-1024 Exchange",
    st_1_desc: "Check stock & proposal",
    st_1_prompt: "Investigate ORD-1024 exchange eligibility, replacement stock, and pending proposals.",
    st_2_title: "ORD-2048 Cancel",
    st_2_desc: "Verify shipment & refund",
    st_2_prompt: "Audit ORD-2048 cancellation eligibility, shipment status, and refund safety.",
    st_3_title: "Orders & Inventory",
    st_3_desc: "Audit all orders & Sagas",
    st_3_prompt: "Summarize all active orders, SKU inventory, pending proposals, and running Sagas.",
    tab_plugins: "Skills",
    tab_commerce: "Approvals",
    tab_automation: "Automations",
    tab_sagas: "Sagas",
    tab_readiness: "Benchmarks",
    approve_exec: "Approve & Execute Saga",
    reject: "Reject",
    inspect: "JSON",
    enable: "Enable",
    pause: "Pause",
    run_now: "Run Now",
    reconcile: "Reconcile",
    locked_core: "Core Locked",
    mounted_ok: "Mounted ✓",
    mount_add: "Mount +",
    ask_agent: "Ask Agent →",
    metrics_btn: "Metrics",
    disable_btn: "Disable",
    proposal_word: "Proposal",
    order_word: "Order",
    refund_word: "Refund",
    paid_word: "Paid",
    addr_word: "Address",
    sec_skills: "Domain Skills",
    sec_hooks: "Lifecycle Security Hooks",
    sec_approvals: "Composite Saga Approvals",
    sec_orders: "Orders (PII-Masked Shipping Addresses)",
    sec_automations: "Autonomous Schedules & Event Monitors",
    sec_jobs: "Persistent Fenced Job Queue",
    sec_sagas: "Distributed Saga Ledger",
    sec_inventory: "Inventory & Refund Oracles",
    sec_benchmarks: "NexusBench Formal Suites",
    sec_readiness: "Feature Readiness Matrix",
    empty_proposals: "No proposals yet.",
    empty_jobs: "No automation jobs triggered yet.",
    empty_sagas: "No Sagas executed yet. Approve a proposal to run a live 5-DB Saga.",
    empty_exps: "No persisted benchmark manifests found.",
    json_modal_default: "Structured Record Inspector",
    exp_modal_prefix: "Experiment: ",
  },
};

const ZH_AGENT_NAMES = {
  auto: "自主路由",
  "commerce-supervisor": "电商售后主管",
  "order-investigator": "订单调查员",
  "finance-investigator": "财务核查员",
  "policy-researcher": "售后政策研究员",
  "result-reviewer": "结果复核员",
};

const ZH_SKILL_NAMES = {
  "product-exchange": "商品换货",
  "refund-investigation": "退款调查",
  "order-cancellation": "订单取消",
  "address-modification": "地址修改",
  "order-audit": "订单审计",
  "policy-analysis": "政策合规分析",
  "refund-reconciliation": "退款对账恢复",
  "trace-analysis": "轨迹诊断分析",
};

const ZH_SAGA_TYPES = {
  "product-exchange": "商品换货",
  "order-cancellation": "取消订单退款",
  "address-modification": "修改收货地址",
};

const ZH_STATUS = {
  PAID: "已支付",
  EXCHANGED: "已换货",
  CANCELLED: "已取消",
  PENDING_APPROVAL: "待人工审批",
  WAITING_FOR_APPROVAL: "待人工审批",
  APPROVED: "已批准",
  REJECTED: "已驳回",
  COMPLETED: "已完成",
  CONFIRMED: "已确认",
  COMPENSATED: "已补偿回滚",
  ENABLED: "已启用",
  PAUSED: "已暂停",
  DRAFT: "草稿",
  READY: "已就绪",
  NOT_INTEGRATED: "未集成",
  UNKNOWN: "状态未知",
  MANUAL_REVIEW_REQUIRED: "需人工核单",
  WAL_SYNC: "WAL 同步",
};

const ZH_TOOL_NAMES = {
  delegate_agent: "自主委派智能体",
  activate_skill: "自主激活技能",
  query_order: "查询订单",
  query_inventory: "查询库存",
  query_sagas: "查询提案与 Saga",
  query_saga: "查询 Saga",
  draft_proposal: "起草待审批提案",
};

/* 0) Zustand-Style External Store: BootstrapState (process-level) vs AppState (reactive) */
const bootstrapState = Object.freeze({
  tenant: "tenant-commerce",
  actor: "operator-1",
  role: "developer_admin",
  clientType: "web_studio",
});

function createStore(initialState, onChange) {
  let current = initialState;
  const listeners = new Set();

  return {
    getState: () => current,
    setState: (updater) => {
      const previous = current;
      const next = typeof updater === "function" ? updater(previous) : updater;
      if (Object.is(next, previous)) return previous;
      current = next;
      if (onChange) onChange({ newState: next, oldState: previous });
      listeners.forEach((listener) => listener());
      return next;
    },
    subscribe: (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    subscribeSelector: (selector, listener) => {
      let lastSlice = selector(current);
      const check = () => {
        const nextSlice = selector(current);
        if (Object.is(nextSlice, lastSlice)) return;
        const prevSlice = lastSlice;
        lastSlice = nextSlice;
        listener(nextSlice, prevSlice);
      };
      listeners.add(check);
      return () => listeners.delete(check);
    },
  };
}

function loadSavedPref(key, fallback) {
  try {
    const raw = window.localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}

const initialSkills = loadSavedPref("nexus.skills", []);
const appStore = createStore(
  {
    lang: loadSavedPref("nexus.lang", "zh") === "en" ? "en" : "zh",
    inChat: false,
    drawerTab: "commerce",
    activeAgent: String(loadSavedPref("nexus.agent", "auto") || "auto"),
    mountedSkills: new Set(Array.isArray(initialSkills) ? initialSkills : []),
    messages: [],
    commerce: null,
    automations: null,
    agents: [],
    skills: [],
    hooks: [],
    mcp: null,
    readiness: [],
    benchmarks: [],
    datasetInfo: null,
    llm: { mode: "offline", provider: "offline", model: "deterministic-sandbox" },
    inspectorMap: new Map(),
  },
  ({ newState, oldState }) => {
    /* Centralized onChange side-effects: persistence & DOM mode sync */
    try {
      if (newState.lang !== oldState.lang) {
        window.localStorage.setItem("nexus.lang", JSON.stringify(newState.lang));
      }
      if (newState.activeAgent !== oldState.activeAgent) {
        window.localStorage.setItem("nexus.agent", JSON.stringify(newState.activeAgent));
      }
      if (newState.mountedSkills !== oldState.mountedSkills) {
        window.localStorage.setItem("nexus.skills", JSON.stringify([...newState.mountedSkills]));
      }
    } catch {
      /* Ignore storage quota/private-mode errors */
    }
    if (newState.inChat !== oldState.inChat) {
      document.body.classList.toggle("in-chat", newState.inChat);
      const topbarEl = document.getElementById("chat-topbar");
      const threadEl = document.getElementById("chat-thread");
      if (topbarEl) topbarEl.hidden = !newState.inChat;
      if (threadEl) threadEl.hidden = !newState.inChat;
    }
  }
);

let state = appStore.getState();
appStore.subscribe(() => {
  state = appStore.getState();
});

const t = (key) => (I18N[state.lang] && I18N[state.lang][key]) || key;

function esc(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function displayAgent(id) {
  if (id === "auto") return state.lang === "zh" ? "自主路由" : "Auto Router";
  return state.lang === "zh" ? ZH_AGENT_NAMES[id] || id : id;
}

function renderMarkdownSafe(raw) {
  const escaped = esc(raw || "");
  const lines = escaped.split(/\r?\n/);
  let html = "";
  let inUl = false;
  let inOl = false;
  let inCode = false;
  let codeBuf = [];
  let inTable = false;
  let tableHeaderDone = false;

  const closeLists = () => {
    if (inUl) {
      html += "</ul>";
      inUl = false;
    }
    if (inOl) {
      html += "</ol>";
      inOl = false;
    }
  };
  const closeTable = () => {
    if (inTable) {
      html += "</tbody></table>";
      inTable = false;
      tableHeaderDone = false;
    }
  };
  const inline = (s) =>
    s
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/`([^`]+)`/g, "<code>$1</code>");

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const trimmed = line.trim();

    if (trimmed.startsWith("```")) {
      closeLists();
      closeTable();
      if (!inCode) {
        inCode = true;
        codeBuf = [];
      } else {
        html += `<pre><code>${codeBuf.join("\n")}</code></pre>`;
        inCode = false;
      }
      continue;
    }
    if (inCode) {
      codeBuf.push(line);
      continue;
    }

    if (!trimmed) {
      closeLists();
      closeTable();
      continue;
    }

    if (/^\|.+\|$/.test(trimmed)) {
      closeLists();
      const cells = trimmed
        .slice(1, -1)
        .split("|")
        .map((c) => c.trim());
      if (cells.every((c) => /^:?-{2,}:?$/.test(c))) {
        continue;
      }
      if (!inTable) {
        html += "<table><thead><tr>" + cells.map((c) => `<th>${inline(c)}</th>`).join("") + "</tr></thead><tbody>";
        inTable = true;
        tableHeaderDone = true;
      } else if (tableHeaderDone) {
        html += "<tr>" + cells.map((c) => `<td>${inline(c)}</td>`).join("") + "</tr>";
      }
      continue;
    }
    closeTable();

    if (/^---+$/.test(trimmed)) {
      closeLists();
      html += "<hr>";
      continue;
    }
    const hMatch = trimmed.match(/^(#{2,4})\s+(.+)$/);
    if (hMatch) {
      closeLists();
      const lvl = hMatch[1].length;
      html += `<h${lvl}>${inline(hMatch[2])}</h${lvl}>`;
      continue;
    }
    if (trimmed.startsWith("&gt; ")) {
      closeLists();
      html += `<blockquote>${inline(trimmed.slice(5))}</blockquote>`;
      continue;
    }
    if (/^[-*]\s+/.test(trimmed)) {
      if (inOl) {
        html += "</ol>";
        inOl = false;
      }
      if (!inUl) {
        html += "<ul>";
        inUl = true;
      }
      html += `<li>${inline(trimmed.replace(/^[-*]\s+/, ""))}</li>`;
      continue;
    }
    if (/^\d+\.\s+/.test(trimmed)) {
      if (inUl) {
        html += "</ul>";
        inUl = false;
      }
      if (!inOl) {
        html += "<ol>";
        inOl = true;
      }
      html += `<li>${inline(trimmed.replace(/^\d+\.\s+/, ""))}</li>`;
      continue;
    }
    closeLists();
    html += `<p>${inline(trimmed)}</p>`;
  }
  if (inCode) html += `<pre><code>${codeBuf.join("\n")}</code></pre>`;
  closeLists();
  closeTable();
  return html || `<p>${escaped}</p>`;
}

function displaySkill(name) {
  return state.lang === "zh" ? ZH_SKILL_NAMES[name] || name : name;
}

function displaySagaType(kind) {
  return state.lang === "zh" ? ZH_SAGA_TYPES[kind] || kind : kind;
}

function displayTool(name) {
  return state.lang === "zh" ? ZH_TOOL_NAMES[name] || name : name;
}

function formatMoney(minor) {
  const n = Number(minor || 0);
  const yuan = (n / 100).toFixed(2);
  return state.lang === "zh" ? `¥${yuan}（${n} 分）` : `¥${yuan} (${n} minor)`;
}

function storeInspectable(key, obj) {
  state.inspectorMap.set(key, obj);
  return key;
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: {
      "Content-Type": "application/json",
      "X-Nexus-Tenant": bootstrapState.tenant,
      "X-Nexus-Actor": bootstrapState.actor,
      "X-Nexus-Role": bootstrapState.role,
      ...(opts.headers || {}),
    },
    ...opts,
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.message || data.error || `HTTP ${res.status}`);
  return data;
}

function toast(msg) {
  const root = document.getElementById("toast-root");
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = msg;
  root.appendChild(el);
  setTimeout(() => el.remove(), 3200);
}

function badgeClass(status) {
  const s = String(status || "").toUpperCase();
  if (["COMPLETED", "CONFIRMED", "APPROVED", "ENABLED", "READY", "EXCHANGED", "SUCCESS", "PAID"].includes(s)) return "badge-ok";
  if (["UNKNOWN", "WAITING_FOR_RECONCILIATION", "WAITING_FOR_APPROVAL", "PENDING_APPROVAL", "DRAFT", "PAUSED", "COMPENSATED", "NOT_INTEGRATED"].includes(s)) return "badge-warn";
  if (["FAILED", "CANCELLED", "MANUAL_REVIEW_REQUIRED", "DISABLED", "REJECTED"].includes(s)) return "badge-err";
  return "badge-info";
}

function badge(status) {
  const raw = String(status || "").toUpperCase();
  const label = state.lang === "zh" ? ZH_STATUS[raw] || status : status;
  return `<span class="badge ${badgeClass(raw)}">${esc(label)}</span>`;
}

/* 1) Synchronized Textarea Mirror & Emerald Caret */
const promptInput = document.getElementById("prompt-input");
const mirrorText = document.getElementById("mirror-text");
const redCaret = document.getElementById("red-caret");
const sendBtn = document.getElementById("btn-send");
const promptRim = document.getElementById("prompt-rim");

function syncPromptMirror() {
  const val = promptInput.value;
  mirrorText.textContent = val;
  const atEnd =
    promptInput.selectionStart === val.length &&
    promptInput.selectionEnd === val.length;
  promptInput.classList.toggle("at-end", atEnd);
  redCaret.classList.toggle("is-hidden", !atEnd);
}

["input", "click", "keyup", "select", "focus", "blur"].forEach((ev) => {
  promptInput.addEventListener(ev, syncPromptMirror);
});

/* 2) Clean Staggered Entrance + Write-On Prompt */
function runEntranceChoreography() {
  const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const initialPrompt = promptInput.value;
  if (reduceMotion || typeof Element.prototype.animate !== "function") {
    syncPromptMirror();
    promptRim.classList.add("rim-live");
    return;
  }

  document.documentElement.classList.add("is-entering");
  const failsafe = setTimeout(() => {
    document.documentElement.classList.remove("is-entering");
    promptRim.classList.add("rim-live");
    syncPromptMirror();
  }, 2200);

  const expo = "cubic-bezier(0.16, 1, 0.3, 1)";
  const settle = "cubic-bezier(0.22, 1, 0.36, 1)";

  const anim = (el, keyframes, delayMs, durationMs, easing) => {
    if (!el) return null;
    const a = el.animate(keyframes, {
      delay: delayMs,
      duration: durationMs,
      easing,
      fill: "both",
    });
    a.finished
      .then(() => {
        el.style.opacity = "1";
        el.style.transform = "none";
        a.cancel();
      })
      .catch(() => {});
    return a;
  };

  anim(document.getElementById("topbar"), [{ opacity: 0, transform: "translateY(-10px)" }, { opacity: 1, transform: "none" }], 60, 560, settle);
  anim(document.getElementById("hl-line-1"), [{ transform: "translateY(108%)" }, { transform: "translateY(0)" }], 120, 760, expo);
  anim(document.getElementById("prompt-shell"), [{ opacity: 0, transform: "translateY(16px) scale(0.99)" }, { opacity: 1, transform: "none" }], 240, 720, settle);
  anim(sendBtn, [{ opacity: 0, transform: "scale(0.82)" }, { opacity: 1, transform: "none" }], 520, 480, expo);
  const lastAnim = anim(document.getElementById("hero-below"), [{ opacity: 0, transform: "translateY(12px)" }, { opacity: 1, transform: "none" }], 580, 620, settle);

  promptInput.value = "";
  mirrorText.textContent = "";
  redCaret.style.opacity = "1";
  let charIdx = 0;
  setTimeout(() => {
    const writer = setInterval(() => {
      charIdx += 2;
      promptInput.value = initialPrompt.slice(0, charIdx);
      syncPromptMirror();
      if (charIdx >= initialPrompt.length) {
        promptInput.value = initialPrompt;
        syncPromptMirror();
        clearInterval(writer);
      }
    }, 18);
  }, 520);

  if (lastAnim) {
    lastAnim.finished
      .then(() => {
        clearTimeout(failsafe);
        document.documentElement.classList.remove("is-entering");
        promptRim.classList.add("rim-live");
      })
      .catch(() => {});
  }
}

/* 3) Backend Data Sync & Uniform Controls Rendering */
async function refreshAll() {
  try {
    const [comm, auto, agents, skills, hooks, mcp, ready, ds, exps, llm] = await Promise.all([
      api("/api/v1/commerce/overview"),
      api("/api/v1/automations"),
      api("/api/v1/studio/agents"),
      api("/api/v1/studio/skills"),
      api("/api/v1/studio/hooks"),
      api("/api/v1/studio/mcp"),
      api("/api/v1/studio/readiness"),
      api("/api/v1/benchmarks/datasets"),
      api("/api/v1/benchmarks/experiments"),
      api("/api/v1/studio/llm"),
    ]);
    appStore.setState((prev) => ({
      ...prev,
      commerce: comm,
      automations: auto,
      agents: agents.items || [],
      skills: skills.items || [],
      hooks: hooks.items || [],
      mcp,
      readiness: ready.items || [],
      datasetInfo: ds,
      benchmarks: exps.items || [],
      llm: llm || prev.llm,
    }));
    renderChrome();
    if (!document.getElementById("context-drawer").hidden) {
      renderDrawerBody();
    }
  } catch (err) {
    toast(state.lang === "zh" ? `状态同步失败：${err.message}` : `Sync error: ${err.message}`);
  }
}

function pendingProposals() {
  const props = (state.commerce && state.commerce.proposals) || [];
  return props.filter((p) => !["APPROVED", "REJECTED"].includes(String(p.status).toUpperCase()));
}

function renderChrome() {
  document.documentElement.lang = state.lang === "zh" ? "zh-CN" : "en";
  document.getElementById("btn-lang").textContent = state.lang === "zh" ? "中 / EN" : "EN / 中文";

  document.querySelectorAll("[data-i18n]").forEach((el) => {
    el.textContent = t(el.getAttribute("data-i18n"));
  });
  document.getElementById("hl-line-1").textContent = t("hl_1");

  const pendingCount = pendingProposals().length;
  document.getElementById("nav-approval-count").textContent = String(pendingCount);

  const skillCount = state.mountedSkills.size;
  const agentLabel = displayAgent(state.activeAgent);
  document.getElementById("composer-agent-name").textContent = agentLabel;
  document.getElementById("mounted-badge").textContent =
    skillCount === 0 ? (state.lang === "zh" ? "自主" : "Auto") : String(skillCount);
  document.getElementById("active-agent-label").textContent = agentLabel;
  document.getElementById("mounted-count-label").textContent =
    skillCount === 0
      ? state.lang === "zh"
        ? "技能自主激活"
        : "Auto Skills"
      : state.lang === "zh"
        ? `${skillCount} 项预设技能`
        : `${skillCount} pinned skills`;

  renderPluginPopover();
}

function renderPluginPopover() {
  const agentsEl = document.getElementById("popover-agents");
  const skillsEl = document.getElementById("popover-skills");

  const autoChoice = `<button type="button" class="agent-choice ${state.activeAgent === "auto" ? "active" : ""}" data-act="select-agent" data-id="auto">${esc(displayAgent("auto"))}</button>`;
  agentsEl.innerHTML =
    autoChoice +
    state.agents
      .map((a) => {
        const id = a.agent_id || a.name;
        const active = id === state.activeAgent ? "active" : "";
        return `<button type="button" class="agent-choice ${active}" data-act="select-agent" data-id="${esc(id)}" title="${esc(id)}">${esc(displayAgent(id))}</button>`;
      })
      .join("");

  skillsEl.innerHTML = state.skills
    .map((s) => {
      const cleanName = s.name || String(s.skill_id || "").replace(/^builtin:/, "");
      const mounted = state.mountedSkills.has(cleanName);
      return `<button type="button" class="skill-toggle ${mounted ? "mounted" : ""}" data-act="toggle-skill" data-id="${esc(cleanName)}" title="${esc(cleanName)}">
        <span>${esc(displaySkill(cleanName))}</span>
        <span>${mounted ? "✓" : "+"}</span>
      </button>`;
    })
    .join("");
}

function togglePluginPopover(forceState) {
  const pop = document.getElementById("plugin-popover");
  const btn = document.getElementById("btn-plugin-popover");
  const nextHidden = typeof forceState === "boolean" ? !forceState : !pop.hidden;
  pop.hidden = nextHidden;
  btn.setAttribute("aria-expanded", String(!nextHidden));
}

/* 4) Live Multi-Turn Agent Conversation Execution */
function setChatMode(enabled) {
  appStore.setState((prev) => (prev.inChat === enabled ? prev : { ...prev, inChat: enabled }));
}

function renderChatThread() {
  const thread = document.getElementById("chat-thread");
  thread.innerHTML = state.messages
    .map((m, idx) => {
      if (m.role === "user") {
        const tags = m.skills.map((s) => `<span class="mini-tag">${esc(displaySkill(s))}</span>`).join("");
        return `<div class="msg-user">
          <div>${esc(m.text)}</div>
          <div class="msg-user-meta">
            <span class="mini-tag">${esc(displayAgent(m.agent))}</span>
            ${tags}
          </div>
        </div>`;
      }

      const traceHtml = (m.tool_trace || [])
        .map((tr) => `<span class="trace-chip">✓ ${esc(displayTool(tr.tool))} · ${esc(tr.evidence_ref)}</span>`)
        .join("");

      let reactHtml = "";
      if (Array.isArray(m.react_steps) && m.react_steps.length > 0) {
        const stepsHtml = m.react_steps
          .map((st) => {
            const isFinal = st.phase === "final";
            const roundTag = isFinal
              ? state.lang === "zh"
                ? `R${st.round} · 完成`
                : `R${st.round} · Final`
              : state.lang === "zh"
                ? `R${st.round} · 思考`
                : `R${st.round} · Thought`;
            const actionsHtml = (st.actions || [])
              .map((ac) => {
                const isMeta = ac.tool === "delegate_agent" || ac.tool === "activate_skill";
                const argsStr = Object.entries(ac.arguments || {})
                  .map(([k, v]) => `${k}=${v}`)
                  .join(", ");
                const actPrefix = state.lang === "zh" ? "行动" : "Action";
                const obsPrefix = state.lang === "zh" ? "观察" : "Obs";
                return `<div class="react-action-row ${isMeta ? "is-meta" : ""}">
                  <div class="react-act-line">${esc(actPrefix)}: ${esc(displayTool(ac.tool))}(${esc(argsStr)})</div>
                  <div class="react-obs-line">${esc(obsPrefix)}: ${esc(ac.observation || ac.evidence_ref)}</div>
                </div>`;
              })
              .join("");
            return `<div class="react-step">
              <div class="react-thought"><span class="react-round-tag">${esc(roundTag)}</span>${esc(st.thought)}</div>
              ${actionsHtml}
            </div>`;
          })
          .join("");

        const skillSummary =
          Array.isArray(m.activated_skills) && m.activated_skills.length > 0
            ? ` · ${state.lang === "zh" ? "技能" : "Skills"}: ${m.activated_skills.map(displaySkill).join(" / ")}`
            : "";
        const panelTitle =
          state.lang === "zh"
            ? `ReAct 推理与执行轨迹（${m.react_steps.length} 轮${skillSummary}）`
            : `ReAct Trace (${m.react_steps.length} rounds${skillSummary})`;
        const toggleHint = state.lang === "zh" ? "展开/收起" : "Toggle";
        reactHtml = `<details class="react-panel" open>
          <summary>
            <span class="react-summary-left"><span class="live-dot"></span><span>${esc(panelTitle)}</span></span>
            <span class="react-toggle-hint">${esc(toggleHint)}</span>
          </summary>
          <div class="react-steps">${stepsHtml}</div>
        </details>`;
      }

      const inspectKey = storeInspectable(`msg-${idx}`, m.raw);
      let proposalCard = "";
      if (m.matchingProposal) {
        const p = m.matchingProposal;
        const canApprove = !["APPROVED", "REJECTED"].includes(String(p.status).toUpperCase());
        proposalCard = `<div class="inline-proposal-card">
          <div class="inline-prop-info">
            <strong>${esc(t("proposal_word"))} ${esc(p.proposal_id)}（${esc(displaySagaType(p.saga_type))}）</strong>
            <span>${esc(t("order_word"))} ${esc(p.order_id)} · ${esc(t("refund_word"))} ${esc(formatMoney(p.estimated_refund_minor))} · ${badge(p.status)}</span>
          </div>
          ${
            canApprove
              ? `<button type="button" class="inline-approve-btn" data-act="approve-proposal" data-id="${esc(p.proposal_id)}">${esc(t("approve_exec"))}</button>`
              : badge(p.status)
          }
        </div>`;
      }

      const llmLabel =
        m.llm && m.llm.mode === "live"
          ? ` · ${esc(m.llm.model)} (${esc(m.llm.input_tokens || 0)}→${esc(m.llm.output_tokens || 0)} tok)`
          : m.streaming && m.llm && m.llm.model
            ? ` · ${esc(m.llm.model)}`
            : "";
      const cacheBadge =
        m.llm && m.llm.mode === "live" && m.llm.input_tokens > 0 && m.llm.cached_input_tokens > 0
          ? `<span class="cache-pill">${state.lang === "zh" ? "缓存命中" : "Cache"} ${Math.round((m.llm.cached_input_tokens / m.llm.input_tokens) * 100)}%</span>`
          : "";
      const statusBar = m.streaming
        ? `<div class="stream-status"><span class="stream-pulse"></span><span>${
            state.lang === "zh" ? "正在流式推理与调用工具..." : "Streaming reasoning & tool calls..."
          }</span></div>`
        : "";
      const bodyHtml = m.streaming
        ? `<div class="agent-summary">${renderMarkdownSafe(m.summary || "")}<span class="stream-caret"></span></div>`
        : `<div class="agent-summary">${renderMarkdownSafe(m.summary)}</div>`;
      const copyLabel = state.lang === "zh" ? "复制" : "Copy";

      return `<div class="msg-agent">
        <div class="agent-head">
          <span class="agent-head-left">
            <span class="${m.streaming ? "stream-pulse" : "live-dot"}"></span>
            <span><strong>${esc(displayAgent(m.agent))}</strong> · ${esc(m.run_id || "...")}${llmLabel}</span>
            ${cacheBadge}
          </span>
          <span class="agent-head-actions">
            ${!m.streaming ? `<button type="button" class="act-btn" data-act="copy-msg" data-idx="${idx}">${esc(copyLabel)}</button>` : ""}
            ${!m.streaming ? `<button type="button" class="act-btn" data-act="inspect" data-key="${esc(inspectKey)}">${esc(t("inspect"))}</button>` : ""}
          </span>
        </div>
        ${statusBar}
        ${reactHtml}
        ${traceHtml ? `<div class="trace-strip">${traceHtml}</div>` : ""}
        ${bodyHtml}
        ${proposalCard}
      </div>`;
    })
    .join("");
  thread.scrollTop = thread.scrollHeight;
}

async function submitPrompt() {
  const text = promptInput.value.trim();
  if (!text) return;

  sendBtn.classList.add("is-pulsing");
  promptRim.classList.add("is-executing");
  setTimeout(() => sendBtn.classList.remove("is-pulsing"), 240);
  const sendRect = sendBtn.getBoundingClientRect();
  emitMatrixPulse(sendRect.left + sendRect.width / 2, sendRect.top + sendRect.height / 2);
  togglePluginPopover(false);

  const mountedSnapshot = [...state.mountedSkills];
  state.messages.push({
    role: "user",
    text,
    agent: state.activeAgent,
    skills: mountedSnapshot,
  });

  const liveMsg = {
    role: "agent",
    streaming: true,
    agent: state.activeAgent,
    run_id: "streaming...",
    summary: "",
    tool_trace: [],
    react_steps: [],
    activated_skills: [...mountedSnapshot],
    delegations: [],
    llm: null,
    matchingProposal: null,
    raw: {},
  };
  state.messages.push(liveMsg);
  setChatMode(true);
  renderChatThread();

  promptInput.value = "";
  syncPromptMirror();

  let currentRound = 1;
  let lastRenderAt = 0;
  const scheduleRender = (force = false) => {
    const now = performance.now();
    if (force || now - lastRenderAt > 45) {
      lastRenderAt = now;
      renderChatThread();
    }
  };

  try {
    const response = await fetch("/api/v1/workspace/stream", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Nexus-Tenant": "tenant-commerce",
        "X-Nexus-Actor": "operator-1",
        "X-Nexus-Role": "developer_admin",
      },
      body: JSON.stringify({
        prompt: text,
        agent_id: state.activeAgent,
        skills: mountedSnapshot,
      }),
    });
    if (!response.ok || !response.body) {
      throw new Error(`HTTP ${response.status}`);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";
    let finalPayload = null;

    const processBlock = (block) => {
      let evName = "message";
      const dataLines = [];
      for (const rawLine of block.split(/\r?\n/)) {
        if (rawLine.startsWith("event:")) evName = rawLine.slice(6).trim();
        else if (rawLine.startsWith("data:")) dataLines.push(rawLine.slice(5).trim());
      }
      if (!dataLines.length) return;
      const payload = JSON.parse(dataLines.join("\n"));

      if (evName === "meta") {
        liveMsg.run_id = payload.run_id || liveMsg.run_id;
        liveMsg.agent = payload.agent_id || liveMsg.agent;
        liveMsg.llm = { mode: payload.mode, model: payload.model };
        scheduleRender(true);
      } else if (evName === "delta") {
        if (payload.round && payload.round !== currentRound) {
          currentRound = payload.round;
          liveMsg.summary = "";
        }
        liveMsg.summary += payload.text || "";
        scheduleRender(false);
      } else if (evName === "react_step") {
        if (payload.step) {
          liveMsg.react_steps.push(payload.step);
          for (const ac of payload.step.actions || []) {
            liveMsg.tool_trace.push({
              tool: ac.tool,
              status: ac.status || "SUCCESS",
              evidence_ref: ac.evidence_ref || "",
            });
          }
          if (payload.step.phase === "react_step") {
            liveMsg.summary = "";
          }
        }
        if (payload.agent_id) liveMsg.agent = payload.agent_id;
        if (Array.isArray(payload.skills)) liveMsg.activated_skills = payload.skills;
        scheduleRender(true);
      } else if (evName === "done") {
        finalPayload = payload;
      } else if (evName === "error") {
        throw new Error(payload.message || "Stream error");
      }
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split(/\r?\n\r?\n/);
      buffer = parts.pop() || "";
      for (const part of parts) {
        if (part.trim()) processBlock(part);
      }
    }
    if (buffer.trim()) processBlock(buffer);

    await refreshAll();

    if (finalPayload) {
      const orderId =
        (finalPayload.order && finalPayload.order.order_id) ||
        (text.includes("2048") ? "ORD-2048" : "ORD-1024");
      const props = (state.commerce && state.commerce.proposals) || [];
      const matchingProposal = props.find((p) => p.order_id === orderId) || null;

      liveMsg.streaming = false;
      liveMsg.agent = finalPayload.agent_id || liveMsg.agent;
      liveMsg.run_id = finalPayload.run_id || liveMsg.run_id;
      liveMsg.summary = finalPayload.summary || liveMsg.summary;
      liveMsg.tool_trace = finalPayload.tool_trace || liveMsg.tool_trace;
      liveMsg.react_steps = finalPayload.react_steps || liveMsg.react_steps;
      liveMsg.activated_skills = finalPayload.skills || liveMsg.activated_skills;
      liveMsg.delegations = finalPayload.delegations || [];
      liveMsg.llm = finalPayload.llm || liveMsg.llm;
      liveMsg.matchingProposal = matchingProposal;
      liveMsg.raw = finalPayload;
    } else {
      liveMsg.streaming = false;
    }
    renderChatThread();
  } catch (err) {
    liveMsg.streaming = false;
    if (!liveMsg.summary) {
      liveMsg.summary = state.lang === "zh" ? `执行中断：${err.message}` : `Run failed: ${err.message}`;
    }
    renderChatThread();
    toast(state.lang === "zh" ? `智能体执行失败：${err.message}` : `Agent run failed: ${err.message}`);
  } finally {
    promptRim.classList.remove("is-executing");
  }
}

sendBtn.addEventListener("click", submitPrompt);
promptInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    submitPrompt();
  }
});

/* 5) Slide-Over Glass Context Drawer Rendering (Approvals / Automations / Sagas / Skills / Benchmarks) */
const contextDrawer = document.getElementById("context-drawer");
const drawerOverlay = document.getElementById("drawer-overlay");

function openContextDrawer(tab) {
  const nextTab = tab || state.drawerTab;
  appStore.setState((prev) =>
    prev.drawerTab === nextTab ? prev : { ...prev, drawerTab: nextTab }
  );
  togglePluginPopover(false);
  document.getElementById("mobile-panel").hidden = true;
  drawerOverlay.hidden = false;
  contextDrawer.hidden = false;
  renderDrawerBody();
}

function closeContextDrawer() {
  drawerOverlay.hidden = true;
  contextDrawer.hidden = true;
}

function renderDrawerBody() {
  document.querySelectorAll("[data-drawer-tab]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.drawerTab === state.drawerTab);
  });

  const body = document.getElementById("context-drawer-body");

  if (state.drawerTab === "plugins") {
    const skillsRows = state.skills
      .map((s) => {
        const cleanName = s.name || String(s.skill_id || "").replace(/^builtin:/, "");
        const mounted = state.mountedSkills.has(cleanName);
        return `<div class="d-row">
          <div>
            <strong>${esc(displaySkill(cleanName))}</strong> ${badge(s.status || "ENABLED")}
            <div class="d-sub">${esc(cleanName)} · ${esc(s.description || "")}</div>
          </div>
          <div class="d-actions">
            <button type="button" class="act-btn ${mounted ? "primary" : ""}" data-act="toggle-skill" data-id="${esc(cleanName)}">
              ${esc(mounted ? t("mounted_ok") : t("mount_add"))}
            </button>
          </div>
        </div>`;
      })
      .join("");

    const hooksRows = state.hooks
      .map((h) => {
        const locked = !h.can_disable;
        const nextAction = h.enabled ? "disable" : "enable";
        return `<div class="d-row">
          <div>
            <strong>${esc(h.name)}</strong> ${badge(h.trust_tier)}
            <div class="d-sub">${(h.events || []).map(esc).join(", ")}</div>
          </div>
          <div class="d-actions">
            ${
              locked
                ? `<button type="button" class="act-btn" disabled>${esc(t("locked_core"))}</button>`
                : `<button type="button" class="act-btn" data-act="toggle-hook" data-id="${esc(h.hook_id)}" data-next="${nextAction}">${esc(h.enabled ? t("disable_btn") : t("enable"))}</button>`
            }
          </div>
        </div>`;
      })
      .join("");

    body.innerHTML = `
      <div class="d-card">
        <div class="d-card-title"><span>${esc(t("sec_skills"))} (${state.skills.length})</span></div>
        ${skillsRows}
      </div>
      <div class="d-card">
        <div class="d-card-title"><span>${esc(t("sec_hooks"))} (${state.hooks.length})</span></div>
        ${hooksRows}
      </div>
    `;
    return;
  }

  if (state.drawerTab === "commerce") {
    const c = state.commerce || { orders: [], proposals: [], inventory: [] };
    const propRows =
      c.proposals
        .map((p, idx) => {
          const k = storeInspectable(`prop-${idx}`, p);
          const pending = !["APPROVED", "REJECTED"].includes(String(p.status).toUpperCase());
          return `<div class="d-row">
            <div>
              <strong>${esc(displaySagaType(p.saga_type))}</strong> · ${esc(p.order_id)} ${badge(p.status)}
              <div class="d-sub">${esc(p.proposal_id)} · ${esc(t("refund_word"))} ${esc(formatMoney(p.estimated_refund_minor))}</div>
            </div>
            <div class="d-actions">
              ${
                pending
                  ? `<button type="button" class="act-btn primary" data-act="approve-proposal" data-id="${esc(p.proposal_id)}">${esc(t("approve_exec"))}</button>
                     <button type="button" class="act-btn" data-act="reject-proposal" data-id="${esc(p.proposal_id)}">${esc(t("reject"))}</button>`
                  : ""
              }
              <button type="button" class="act-btn" data-act="inspect" data-key="${esc(k)}">${esc(t("inspect"))}</button>
            </div>
          </div>`;
        })
        .join("") || `<div class="d-sub">${esc(t("empty_proposals"))}</div>`;

    const orderRows = c.orders
      .map(
        (o) => `<div class="d-row">
          <div>
            <strong>${esc(o.order_id)}</strong> ${badge(o.status)}
            <div class="d-sub">${esc(t("paid_word"))} ${esc(formatMoney(o.paid_minor))} · ${esc(t("addr_word"))}：${esc(o.shipping_address_ref)}</div>
          </div>
          <div class="d-actions">
            <button type="button" class="act-btn" data-act="ask-order" data-order="${esc(o.order_id)}">${esc(t("ask_agent"))}</button>
          </div>
        </div>`
      )
      .join("");

    body.innerHTML = `
      <div class="d-card">
        <div class="d-card-title"><span>${esc(t("sec_approvals"))} (${c.proposals.length})</span></div>
        ${propRows}
      </div>
      <div class="d-card">
        <div class="d-card-title"><span>${esc(t("sec_orders"))}</span></div>
        ${orderRows}
      </div>
    `;
    return;
  }

  if (state.drawerTab === "automation") {
    const a = state.automations || { automations: [], jobs: [] };
    const autoRows = a.automations
      .map(
        (item) => `<div class="d-row">
          <div>
            <strong>${esc(item.name)}</strong> ${badge(item.status)}
            <div class="d-sub">${esc(item.trigger_type)} · ${esc(displayAgent(item.target_agent))}</div>
          </div>
          <div class="d-actions">
            <button type="button" class="act-btn" data-act="auto-enable" data-id="${esc(item.automation_id)}">${esc(t("enable"))}</button>
            <button type="button" class="act-btn" data-act="auto-pause" data-id="${esc(item.automation_id)}">${esc(t("pause"))}</button>
            <button type="button" class="act-btn primary" data-act="auto-run" data-id="${esc(item.automation_id)}">${esc(t("run_now"))}</button>
          </div>
        </div>`
      )
      .join("");

    const jobRows =
      a.jobs
        .map(
          (j) => `<div class="d-row">
            <div>
              <strong>${esc(j.job_id)}</strong> ${badge(j.status)}
              <div class="d-sub">${esc(j.automation_id)} · Epoch ${esc(j.ownership_epoch)}</div>
            </div>
          </div>`
        )
        .join("") || `<div class="d-sub">${esc(t("empty_jobs"))}</div>`;

    body.innerHTML = `
      <div class="d-card">
        <div class="d-card-title"><span>${esc(t("sec_automations"))} (${a.automations.length})</span></div>
        ${autoRows}
      </div>
      <div class="d-card">
        <div class="d-card-title"><span>${esc(t("sec_jobs"))} (${a.jobs.length})</span></div>
        ${jobRows}
      </div>
    `;
    return;
  }

  if (state.drawerTab === "sagas") {
    const c = state.commerce || { sagas: [], inventory: [], refunds: [] };
    const sagaRows =
      c.sagas
        .map((s, idx) => {
          const k = storeInspectable(`saga-${idx}`, s);
          const stepsLabel = state.lang === "zh" ? `${(s.steps || []).length} 个步骤` : `${(s.steps || []).length} steps`;
          return `<div class="d-row">
            <div>
              <strong>${esc(displaySagaType(s.saga_type))}</strong> · ${esc(s.order_id)} ${badge(s.execution_status)}
              <div class="d-sub">${esc(s.saga_id)} · Epoch ${esc(s.ownership_epoch)} · ${esc(stepsLabel)}</div>
            </div>
            <div class="d-actions">
              <button type="button" class="act-btn" data-act="saga-reconcile" data-id="${esc(s.saga_id)}">${esc(t("reconcile"))}</button>
              <button type="button" class="act-btn" data-act="inspect" data-key="${esc(k)}">${esc(t("inspect"))}</button>
            </div>
          </div>`;
        })
        .join("") || `<div class="d-sub">${esc(t("empty_sagas"))}</div>`;

    const invRows = c.inventory
      .map(
        (i) => `<div class="d-row">
          <div>
            <strong>${esc(i.sku_id)}</strong>
            <div class="d-sub">${
              state.lang === "zh"
                ? `总库存 ${esc(i.total_stock)} · 可用 ${esc(i.available_stock)} · 预占 ${esc(i.reserved_stock)} · 已分配 ${esc(i.allocated_stock)}`
                : `Total ${esc(i.total_stock)} · Available ${esc(i.available_stock)} · Reserved ${esc(i.reserved_stock)} · Allocated ${esc(i.allocated_stock)}`
            }</div>
          </div>
          ${badge("WAL_SYNC")}
        </div>`
      )
      .join("");

    const refundTail = state.lang === "zh" ? `退款单数：${c.refunds.length}` : `Refunds: ${c.refunds.length}`;
    body.innerHTML = `
      <div class="d-card">
        <div class="d-card-title"><span>${esc(t("sec_sagas"))} (${c.sagas.length})</span></div>
        ${sagaRows}
      </div>
      <div class="d-card">
        <div class="d-card-title"><span>${esc(t("sec_inventory"))}（${refundTail}）</span></div>
        ${invRows}
      </div>
    `;
    return;
  }

  /* Benchmarks & Feature Readiness Matrix */
  const expRows =
    state.benchmarks
      .map((ex, idx) => {
        const k = storeInspectable(`exp-${idx}`, ex);
        return `<div class="d-row">
          <div>
            <strong>${esc(ex.experiment_id)}</strong> ${badge(ex.status || "COMPLETED")}
            <div class="d-sub">${state.lang === "zh" ? `数据集划分：${esc(ex.split)} · 随机种子 ${esc(ex.random_seed)}` : `Split: ${esc(ex.split)} · Seed ${esc(ex.random_seed)}`}</div>
          </div>
          <div class="d-actions">
            <button type="button" class="act-btn" data-act="inspect-exp" data-id="${esc(ex.experiment_id)}" data-key="${esc(k)}">${esc(t("metrics_btn"))}</button>
          </div>
        </div>`;
      })
      .join("") || `<div class="d-sub">${esc(t("empty_exps"))}</div>`;

  const readyRows = state.readiness
    .map(
      (r) => `<div class="d-row">
        <div>
          <strong>${esc(r.feature)}</strong>
          <div class="d-sub">${esc(r.limitations)}</div>
        </div>
        <div>${badge(r.backend)}</div>
      </div>`
    )
    .join("");

  body.innerHTML = `
    <div class="d-card">
      <div class="d-card-title"><span>${esc(t("sec_benchmarks"))} (${state.benchmarks.length})</span></div>
      ${expRows}
    </div>
    <div class="d-card">
      <div class="d-card-title"><span>${esc(t("sec_readiness"))}</span></div>
      ${readyRows}
    </div>
  `;
}

/* 6) Unified CSP-Clean Event Delegation */
function openJsonModal(title, obj) {
  document.getElementById("json-modal-title").textContent = title;
  document.getElementById("json-modal-body").textContent = JSON.stringify(obj, null, 2);
  document.getElementById("json-modal").hidden = false;
}

document.addEventListener("click", async (e) => {
  const drawerTrigger = e.target.closest("[data-open-drawer]");
  if (drawerTrigger) {
    openContextDrawer(drawerTrigger.dataset.openDrawer);
    return;
  }

  const tabBtn = e.target.closest("[data-drawer-tab]");
  if (tabBtn) {
    const nextTab = tabBtn.dataset.drawerTab;
    appStore.setState((prev) =>
      prev.drawerTab === nextTab ? prev : { ...prev, drawerTab: nextTab }
    );
    renderDrawerBody();
    return;
  }

  const starter = e.target.closest("[data-starter-key]");
  if (starter) {
    promptInput.value = t(starter.dataset.starterKey);
    syncPromptMirror();
    submitPrompt();
    return;
  }

  const actEl = e.target.closest("[data-act]");
  if (!actEl) {
    const pop = document.getElementById("plugin-popover");
    if (
      !pop.hidden &&
      !e.target.closest("#plugin-popover") &&
      !e.target.closest("#btn-plugin-popover") &&
      !e.target.closest("#btn-agent-pill")
    ) {
      togglePluginPopover(false);
    }
    return;
  }

  const act = actEl.dataset.act;
  try {
    if (act === "open-popover") {
      togglePluginPopover();
    } else if (act === "select-agent") {
      const nextAgent = actEl.dataset.id;
      appStore.setState((prev) =>
        prev.activeAgent === nextAgent ? prev : { ...prev, activeAgent: nextAgent }
      );
      renderChrome();
      toast(
        state.lang === "zh"
          ? `已切换主控智能体：${displayAgent(state.activeAgent)}`
          : `Supervisor switched to ${state.activeAgent}`
      );
    } else if (act === "toggle-skill") {
      const sid = actEl.dataset.id;
      appStore.setState((prev) => {
        const nextSkills = new Set(prev.mountedSkills);
        if (nextSkills.has(sid)) nextSkills.delete(sid);
        else nextSkills.add(sid);
        return { ...prev, mountedSkills: nextSkills };
      });
      const r = actEl.getBoundingClientRect();
      emitMatrixPulse(r.left + r.width / 2, r.top + r.height / 2);
      renderChrome();
      if (!contextDrawer.hidden && state.drawerTab === "plugins") renderDrawerBody();
    } else if (act === "toggle-hook") {
      const hid = actEl.dataset.id;
      const next = actEl.dataset.next;
      await api(`/api/v1/studio/hooks/${encodeURIComponent(hid)}/${next}`, { method: "POST" });
      toast(state.lang === "zh" ? `钩子 ${hid} 已切换为 ${next}` : `Hook ${hid} -> ${next}`);
      await refreshAll();
    } else if (act === "approve-proposal") {
      const pid = actEl.dataset.id;
      const r = actEl.getBoundingClientRect();
      emitMatrixPulse(r.left + r.width / 2, r.top + r.height / 2);
      const res = await api(`/api/v1/commerce/proposals/${pid}/approve`, { method: "POST" });
      toast(
        state.lang === "zh"
          ? `Saga 执行完成：${ZH_STATUS[res.saga.execution_status] || res.saga.execution_status}`
          : `Saga executed: ${res.saga.execution_status}`
      );
      await refreshAll();
      if (state.inChat) {
        state.messages.push({
          role: "agent",
          agent: state.activeAgent,
          run_id: res.saga.saga_id,
          summary:
            state.lang === "zh"
              ? `已批准提案 ${pid}。分布式 Saga ${res.saga.saga_id} 执行结束，最终状态：${ZH_STATUS[res.saga.execution_status] || res.saga.execution_status}（Epoch ${res.saga.ownership_epoch}）。`
              : `Approved proposal ${pid}. Distributed Saga ${res.saga.saga_id} finished with status ${res.saga.execution_status} (Epoch ${res.saga.ownership_epoch}).`,
          tool_trace: (res.saga.steps || []).map((st) => ({
            tool: st.operation_type,
            evidence_ref: st.step_status,
          })),
          matchingProposal: null,
          raw: res.saga,
        });
        renderChatThread();
      }
    } else if (act === "reject-proposal") {
      const pid = actEl.dataset.id;
      await api(`/api/v1/commerce/proposals/${pid}/reject`, { method: "POST" });
      toast(state.lang === "zh" ? `提案 ${pid} 已驳回` : `Proposal ${pid} rejected`);
      await refreshAll();
    } else if (act === "ask-order") {
      const oid = actEl.dataset.order;
      closeContextDrawer();
      promptInput.value =
        state.lang === "zh"
          ? `请核查订单 ${oid} 的状态、对应库存以及当前关联的 Saga 进展。`
          : `Investigate ${oid} eligibility, stock, and active Sagas.`;
      syncPromptMirror();
      submitPrompt();
    } else if (act === "auto-enable") {
      await api(`/api/v1/automations/${actEl.dataset.id}/enable`, { method: "POST" });
      toast(state.lang === "zh" ? "自动化任务已授权并启用" : "Automation granted & enabled");
      await refreshAll();
    } else if (act === "auto-pause") {
      await api(`/api/v1/automations/${actEl.dataset.id}/pause`, { method: "POST" });
      toast(state.lang === "zh" ? "自动化任务已暂停" : "Automation paused");
      await refreshAll();
    } else if (act === "auto-run") {
      const r = await api(`/api/v1/automations/${actEl.dataset.id}/run`, {
        method: "POST",
        body: JSON.stringify({ idempotency_key: `manual-${Date.now()}` }),
      });
      toast(
        r.deduplicated
          ? state.lang === "zh"
            ? "已幂等拦截重复触发"
            : "Deduplicated duplicate trigger"
          : state.lang === "zh"
            ? `任务已入队：${r.job_id || (r.job && r.job.job_id) || "OK"}`
            : `Job queued: ${r.job_id || (r.job && r.job.job_id) || "OK"}`
      );
      await refreshAll();
    } else if (act === "saga-reconcile") {
      const r = await api(`/api/v1/commerce/sagas/${actEl.dataset.id}/reconcile`, { method: "POST" });
      toast(
        state.lang === "zh"
          ? `对账恢复完成：${ZH_STATUS[r.execution_status] || r.execution_status}`
          : `Reconciled: ${r.execution_status}`
      );
      await refreshAll();
    } else if (act === "copy-msg") {
      const idx = Number(actEl.dataset.idx);
      const target = state.messages[idx];
      if (target && navigator.clipboard) {
        await navigator.clipboard.writeText(target.summary || "");
        toast(state.lang === "zh" ? "已复制回复内容" : "Response copied");
      }
    } else if (act === "inspect") {
      const obj = state.inspectorMap.get(actEl.dataset.key) || {};
      openJsonModal(t("json_modal_default"), obj);
    } else if (act === "inspect-exp") {
      const eid = actEl.dataset.id;
      const full = await api(`/api/v1/benchmarks/experiments/${encodeURIComponent(eid)}`);
      openJsonModal(`${t("exp_modal_prefix")}${eid}`, full);
    }
  } catch (err) {
    toast(err.message);
  }
});

/* Topbar & Modal Controls */
document.getElementById("btn-plugin-popover").addEventListener("click", () => {
  togglePluginPopover();
});
document.getElementById("btn-close-drawer").addEventListener("click", closeContextDrawer);
drawerOverlay.addEventListener("click", closeContextDrawer);
document.getElementById("btn-refresh").addEventListener("click", refreshAll);

document.getElementById("json-modal-close").addEventListener("click", () => {
  document.getElementById("json-modal").hidden = true;
});
document.getElementById("json-modal-backdrop").addEventListener("click", () => {
  document.getElementById("json-modal").hidden = true;
});

document.getElementById("btn-lang").addEventListener("click", () => {
  const prevDefault = t("default_prompt");
  appStore.setState((prev) => ({ ...prev, lang: prev.lang === "zh" ? "en" : "zh" }));
  if (promptInput.value.trim() === prevDefault.trim()) {
    promptInput.value = t("default_prompt");
    syncPromptMirror();
  }
  renderChrome();
  if (state.inChat) renderChatThread();
  if (!contextDrawer.hidden) renderDrawerBody();
});

document.getElementById("btn-new-chat").addEventListener("click", () => {
  appStore.setState((prev) => ({ ...prev, messages: [], inChat: false }));
  closeContextDrawer();
  promptInput.value = t("default_prompt");
  syncPromptMirror();
  promptInput.focus();
});
document.getElementById("brand-reset").addEventListener("click", (e) => {
  e.preventDefault();
  setChatMode(false);
  closeContextDrawer();
});
document.getElementById("btn-back-cover").addEventListener("click", () => setChatMode(false));
document.getElementById("btn-clear-thread").addEventListener("click", () => {
  appStore.setState((prev) => ({ ...prev, messages: [], inChat: false }));
});

const burgerBtn = document.getElementById("btn-burger");
const mobilePanel = document.getElementById("mobile-panel");
burgerBtn.addEventListener("click", () => {
  const nextOpen = mobilePanel.hidden;
  mobilePanel.hidden = !nextOpen;
  burgerBtn.setAttribute("aria-expanded", String(nextOpen));
  burgerBtn.setAttribute("aria-label", nextOpen ? "关闭菜单" : "打开菜单");
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    document.getElementById("json-modal").hidden = true;
    togglePluginPopover(false);
    mobilePanel.hidden = true;
    closeContextDrawer();
  }
});

/* 7) Calm Architectural Dot-Matrix Backdrop Canvas */
const matrixPulses = [];

function emitMatrixPulse(x, y) {
  matrixPulses.push({
    x,
    y,
    born: performance.now(),
  });
  if (matrixPulses.length > 5) matrixPulses.shift();
}

function initMatrixCanvas() {
  const canvas = document.getElementById("matrix-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)");
  let width = 0;
  let height = 0;
  let dpr = 1;
  const pointer = { x: -9999, y: -9999, tx: -9999, ty: -9999, active: false };

  function resize() {
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    width = window.innerWidth;
    height = window.innerHeight;
    canvas.width = Math.floor(width * dpr);
    canvas.height = Math.floor(height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  resize();
  window.addEventListener("resize", resize);

  window.addEventListener(
    "pointermove",
    (e) => {
      pointer.tx = e.clientX;
      pointer.ty = e.clientY;
      pointer.active = true;
    },
    { passive: true }
  );
  document.documentElement.addEventListener("pointerleave", () => {
    pointer.active = false;
  });

  function drawFrame(now) {
    ctx.clearRect(0, 0, width, height);
    const time = now * 0.001;

    if (pointer.active) {
      if (pointer.x < -1000) {
        pointer.x = pointer.tx;
        pointer.y = pointer.ty;
      } else {
        pointer.x += (pointer.tx - pointer.x) * 0.14;
        pointer.y += (pointer.ty - pointer.y) * 0.14;
      }
    } else {
      pointer.x = -9999;
      pointer.y = -9999;
    }

    for (let i = matrixPulses.length - 1; i >= 0; i--) {
      if (now - matrixPulses[i].born > 1500) matrixPulses.splice(i, 1);
    }

    const spacing = 28;
    const cols = Math.ceil(width / spacing) + 1;
    const rows = Math.ceil(height / spacing) + 1;
    const cx = width * 0.5;
    const cy = height * 0.48;

    for (let r = 0; r < rows; r++) {
      const baseY = r * spacing;
      const ny = (baseY - cy) / Math.max(height, 1);

      for (let c = 0; c < cols; c++) {
        const baseX = c * spacing;
        const nx = (baseX - cx) / Math.max(width, 1);

        const wave1 = Math.sin(nx * 4.2 + time * 0.72) * Math.cos(ny * 3.6 - time * 0.55);
        const wave2 = Math.sin((nx - ny * 1.2) * 4.8 + time * 0.88) * 0.45;
        const crest = (wave1 + wave2 + 1.45) / 2.9;

        let dx = 0;
        let dy = Math.sin(nx * 3.8 + time * 0.75) * 1.4;
        let hoverBoost = 0;

        const pdx = baseX - pointer.x;
        const pdy = baseY - pointer.y;
        const pDistSq = pdx * pdx + pdy * pdy;
        if (pDistSq < 26000) {
          const pDist = Math.sqrt(pDistSq) || 1;
          const falloff = 1 - pDist / 161;
          hoverBoost = falloff * falloff;
          dx += (pdx / pDist) * hoverBoost * 2.8;
          dy += (pdy / pDist) * hoverBoost * 2.8;
        }

        let pulseBoost = 0;
        for (let p = 0; p < matrixPulses.length; p++) {
          const mp = matrixPulses[p];
          const age = (now - mp.born) * 0.001;
          const radius = age * 520;
          const dist = Math.hypot(baseX - mp.x, baseY - mp.y);
          const ringDelta = Math.abs(dist - radius);
          if (ringDelta < 42) {
            const local = (1 - ringDelta / 42) * Math.max(0, 1 - age / 1.5);
            if (local > pulseBoost) pulseBoost = local;
          }
        }

        const x = baseX + dx;
        const y = baseY + dy;
        const energy = Math.min(1, crest * 0.48 + hoverBoost * 0.75 + pulseBoost);
        const dotRadius = 0.8 + energy * 1.1;

        if (pulseBoost > 0.16 || hoverBoost > 0.2) {
          const alpha = Math.min(0.78, 0.18 + energy * 0.58);
          ctx.fillStyle = `rgba(16, 185, 129, ${alpha.toFixed(3)})`;
        } else if (crest > 0.8) {
          const alpha = 0.11 + (crest - 0.8) * 0.55;
          ctx.fillStyle = `rgba(16, 185, 129, ${alpha.toFixed(3)})`;
        } else {
          const alpha = 0.042 + crest * 0.1;
          ctx.fillStyle = `rgba(203, 213, 225, ${alpha.toFixed(3)})`;
        }

        ctx.beginPath();
        ctx.arc(x, y, dotRadius, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    if (!reduceMotion.matches) {
      requestAnimationFrame(drawFrame);
    }
  }

  requestAnimationFrame(drawFrame);
}

/* Boot */
initMatrixCanvas();
syncPromptMirror();
runEntranceChoreography();
refreshAll();
