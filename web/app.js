/* Nexus Platform v1.0 — Draftwise-Inspired Agent Studio, Plugin Mounter & Live Workspace */

const I18N = {
  en: {
    workspace_label: "Business Workspace",
    control_label: "Developer Control Plane",
    hl_1: "Agent Studio",
    hl_2: "Command With Certainty",
    nav_plugins: "Plugins & Skills",
    nav_commerce: "Approvals",
    nav_automation: "Automations",
    nav_sagas: "Saga Ledger",
    nav_readiness: "Benchmarks",
    nav_landing: "Landing ↗",
    new_session: "+ New Session",
    back_cover: "Studio cover",
    clear_chat: "Clear",
    plugins_btn: "Plugins",
    mount_title: "Agent Capabilities & Plugins",
    mount_sub: "Select active supervisor & mounted domain skills",
    all_extensions: "Manage all →",
    active_agent: "Active Agent Persona",
    domain_skills: "Mountable Domain Skills & MCP Packs",
    browse_plugins: "Mount Plugins",
    review_approvals: "Pending Approvals",
    reel_label: "WAL_ONLINE // P6.3 TELEMETRY",
    tab_plugins: "Plugins",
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
  },
  zh: {
    workspace_label: "企业业务工作台 (Business Workspace)",
    control_label: "开发者控制平面",
    hl_1: "NEXUS 智能体舱",
    hl_2: "确定性执行每一笔业务",
    nav_plugins: "插件与技能",
    nav_commerce: "待办审批",
    nav_automation: "自动化任务",
    nav_sagas: "Saga 账本",
    nav_readiness: "评测矩阵",
    nav_landing: "落地页 ↗",
    new_session: "+ 新建会话",
    back_cover: "返回封面",
    clear_chat: "清空",
    plugins_btn: "插件仓",
    mount_title: "Agent 能力与插件挂载",
    mount_sub: "选择当前主控智能体并挂载领域技能包",
    all_extensions: "全部扩展 →",
    active_agent: "当前主控智能体",
    domain_skills: "可挂载领域技能 (Skills & MCP)",
    browse_plugins: "配置插件与技能",
    review_approvals: "待审批提案",
    reel_label: "WAL_ONLINE // P6.3 实时遥测",
    tab_plugins: "插件与钩子",
    tab_commerce: "审批与订单",
    tab_automation: "自动化",
    tab_sagas: "Saga 账本",
    tab_readiness: "评测矩阵",
    approve_exec: "批准并执行 Saga",
    reject: "驳回",
    inspect: "详情",
    enable: "启用",
    pause: "暂停",
    run_now: "立即运行",
    reconcile: "核对恢复",
    locked_core: "核心锁定",
  },
};

const state = {
  lang: "en",
  inChat: false,
  drawerTab: "plugins",
  activeAgent: "commerce-supervisor",
  mountedSkills: new Set(["product-exchange", "refund-investigation"]),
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
  inspectorMap: new Map(),
};

const t = (key) => (I18N[state.lang] && I18N[state.lang][key]) || key;

function esc(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function storeInspectable(key, obj) {
  state.inspectorMap.set(key, obj);
  return key;
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: {
      "Content-Type": "application/json",
      "X-Nexus-Tenant": "tenant-commerce",
      "X-Nexus-Actor": "operator-1",
      "X-Nexus-Role": "developer_admin",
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
  setTimeout(() => el.remove(), 3400);
}

function badgeClass(status) {
  const s = String(status || "").toUpperCase();
  if (["COMPLETED", "CONFIRMED", "APPROVED", "ENABLED", "READY", "EXCHANGED", "SUCCESS"].includes(s)) return "badge-ok";
  if (["UNKNOWN", "WAITING_FOR_RECONCILIATION", "WAITING_FOR_APPROVAL", "PENDING_APPROVAL", "DRAFT", "PAUSED", "COMPENSATED", "NOT_INTEGRATED"].includes(s)) return "badge-warn";
  if (["FAILED", "CANCELLED", "MANUAL_REVIEW_REQUIRED", "DISABLED", "REJECTED"].includes(s)) return "badge-err";
  return "badge-info";
}

function badge(status) {
  return `<span class="badge ${badgeClass(status)}">${esc(status)}</span>`;
}

/* 1) Draftwise Synchronized Textarea Mirror & Crimson Caret */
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

/* 2) Draftwise Staggered Web Animations API Entrance + Write-On Prompt */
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
  }, 2500);

  const expo = "cubic-bezier(0.16, 1, 0.3, 1)";
  const settle = "cubic-bezier(0.22, 1, 0.36, 1)";
  const quart = "cubic-bezier(0.25, 1, 0.5, 1)";

  const anim = (el, keyframes, delayMs, durationMs, easing) => {
    if (!el) return null;
    const a = el.animate(keyframes, {
      delay: delayMs,
      duration: durationMs,
      easing,
      fill: "both",
    });
    a.finished.then(() => {
      el.style.opacity = "1";
      el.style.transform = "none";
      a.cancel();
    }).catch(() => {});
    return a;
  };

  anim(document.getElementById("hl-line-1"), [{ transform: "translateY(108%)" }, { transform: "translateY(0)" }], 80, 900, expo);
  anim(document.getElementById("hl-line-2"), [{ transform: "translateY(108%)" }, { transform: "translateY(0)" }], 180, 900, expo);
  anim(document.getElementById("topbar"), [{ opacity: 0, transform: "translateY(-14px)" }, { opacity: 1, transform: "none" }], 240, 660, settle);
  anim(document.getElementById("prompt-shell"), [{ opacity: 0, transform: "translateY(22px) scale(0.985)" }, { opacity: 1, transform: "none" }], 380, 880, settle);
  anim(sendBtn, [{ opacity: 0, transform: "scale(0.75)" }, { opacity: 1, transform: "none" }], 720, 560, expo);
  anim(document.getElementById("hero-below"), [{ opacity: 0, transform: "translateY(16px)" }, { opacity: 1, transform: "none" }], 780, 720, settle);
  const lastAnim = anim(document.getElementById("bottom-bar"), [{ opacity: 0, transform: "translateY(12px)" }, { opacity: 1, transform: "none" }], 960, 640, quart);

  /* Typewriter write-on for prompt text with crimson caret leading */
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
  }, 820);

  if (lastAnim) {
    lastAnim.finished.then(() => {
      clearTimeout(failsafe);
      document.documentElement.classList.remove("is-entering");
      promptRim.classList.add("rim-live");
    }).catch(() => {});
  }
}

/* 3) Backend Data Sync & Mounted Capabilities Rendering */
async function refreshAll() {
  try {
    const [comm, auto, agents, skills, hooks, mcp, ready, ds, exps] = await Promise.all([
      api("/api/v1/commerce/overview"),
      api("/api/v1/automations"),
      api("/api/v1/studio/agents"),
      api("/api/v1/studio/skills"),
      api("/api/v1/studio/hooks"),
      api("/api/v1/studio/mcp"),
      api("/api/v1/studio/readiness"),
      api("/api/v1/benchmarks/datasets"),
      api("/api/v1/benchmarks/experiments"),
    ]);
    state.commerce = comm;
    state.automations = auto;
    state.agents = agents.items || [];
    state.skills = skills.items || [];
    state.hooks = hooks.items || [];
    state.mcp = mcp;
    state.readiness = ready.items || [];
    state.datasetInfo = ds;
    state.benchmarks = exps.items || [];
    renderChrome();
    if (!document.getElementById("context-drawer").hidden) {
      renderDrawerBody();
    }
  } catch (err) {
    toast(`Sync error: ${err.message}`);
  }
}

function pendingProposals() {
  const props = (state.commerce && state.commerce.proposals) || [];
  return props.filter((p) => !["APPROVED", "REJECTED"].includes(String(p.status).toUpperCase()));
}

function renderChrome() {
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    el.textContent = t(el.getAttribute("data-i18n"));
  });
  document.getElementById("hl-line-1").textContent = t("hl_1");
  document.getElementById("hl-line-2").textContent = t("hl_2");

  const pendingCount = pendingProposals().length;
  document.getElementById("nav-approval-count").textContent = String(pendingCount);
  document.getElementById("cta-approval-count").textContent = String(pendingCount);

  /* Mounted chips inside the prompt toolbar */
  const mountedList = [...state.mountedSkills];
  const totalMounted = 1 + mountedList.length; // active persona + mounted skills
  document.getElementById("mounted-badge").textContent = String(totalMounted);
  document.getElementById("active-agent-label").textContent = state.activeAgent;
  document.getElementById("mounted-count-label").textContent = `${mountedList.length} skills mounted`;

  const chipsEl = document.getElementById("mounted-chips");
  const agentChip = `<button type="button" class="mount-chip is-agent" data-act="open-popover" title="Active Supervisor">@${esc(state.activeAgent)}</button>`;
  const skillChips = mountedList
    .slice(0, 3)
    .map(
      (sid) =>
        `<button type="button" class="mount-chip" data-act="toggle-skill" data-id="${esc(sid)}" title="Click to unmount">${esc(sid)} ×</button>`
    )
    .join("");
  const extraChip =
    mountedList.length > 3
      ? `<span class="mount-chip">+${mountedList.length - 3}</span>`
      : "";
  chipsEl.innerHTML = agentChip + skillChips + extraChip;

  renderPluginPopover();
}

function renderPluginPopover() {
  const agentsEl = document.getElementById("popover-agents");
  const skillsEl = document.getElementById("popover-skills");

  agentsEl.innerHTML = state.agents
    .map((a) => {
      const id = a.agent_id || a.name;
      const active = id === state.activeAgent ? "active" : "";
      return `<button type="button" class="agent-choice ${active}" data-act="select-agent" data-id="${esc(id)}">@${esc(id)}</button>`;
    })
    .join("");

  skillsEl.innerHTML = state.skills
    .map((s) => {
      const cleanName = s.name || String(s.skill_id || "").replace(/^builtin:/, "");
      const mounted = state.mountedSkills.has(cleanName);
      return `<button type="button" class="skill-toggle ${mounted ? "mounted" : ""}" data-act="toggle-skill" data-id="${esc(cleanName)}">
        <span>${esc(cleanName)}</span>
        <span>${mounted ? "✓" : "+"}</span>
      </button>`;
    })
    .join("");
}

/* 4) Live Multi-Turn Agent Conversation Execution */
function setChatMode(enabled) {
  state.inChat = enabled;
  document.body.classList.toggle("in-chat", enabled);
  document.getElementById("chat-topbar").hidden = !enabled;
  document.getElementById("chat-thread").hidden = !enabled;
}

function renderChatThread() {
  const thread = document.getElementById("chat-thread");
  thread.innerHTML = state.messages
    .map((m, idx) => {
      if (m.role === "user") {
        const tags = m.skills.map((s) => `<span class="mini-tag">${esc(s)}</span>`).join("");
        return `<div class="msg-user">
          <div>${esc(m.text)}</div>
          <div class="msg-user-meta">
            <span class="mini-tag">@${esc(m.agent)}</span>
            ${tags}
          </div>
        </div>`;
      }

      const traceHtml = (m.tool_trace || [])
        .map((tr) => `<span class="trace-chip">✓ ${esc(tr.tool)} · ${esc(tr.evidence_ref)}</span>`)
        .join("");

      const inspectKey = storeInspectable(`msg-${idx}`, m.raw);
      let proposalCard = "";
      if (m.matchingProposal) {
        const p = m.matchingProposal;
        const canApprove = !["APPROVED", "REJECTED"].includes(String(p.status).toUpperCase());
        proposalCard = `<div class="inline-proposal-card">
          <div class="inline-prop-info">
            <strong>Proposal ${esc(p.proposal_id)} (${esc(p.saga_type)})</strong>
            <span>Order ${esc(p.order_id)} · Refund ${esc(p.estimated_refund_minor)} minor · ${esc(p.status)}</span>
          </div>
          ${
            canApprove
              ? `<button type="button" class="inline-approve-btn" data-act="approve-proposal" data-id="${esc(p.proposal_id)}">${esc(t("approve_exec"))}</button>`
              : badge(p.status)
          }
        </div>`;
      }

      return `<div class="msg-agent">
        <div class="agent-head">
          <span><strong>@${esc(m.agent)}</strong> · Run ${esc(m.run_id)}</span>
          <button type="button" class="act-btn" data-act="inspect" data-key="${esc(inspectKey)}">${esc(t("inspect"))}</button>
        </div>
        <div class="trace-strip">${traceHtml}</div>
        <p class="agent-summary">${esc(m.summary)}</p>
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
  setTimeout(() => sendBtn.classList.remove("is-pulsing"), 260);
  const sendRect = sendBtn.getBoundingClientRect();
  emitMatrixPulse(sendRect.left + sendRect.width / 2, sendRect.top + sendRect.height / 2, "emerald");
  document.getElementById("plugin-popover").hidden = true;

  const mountedSnapshot = [...state.mountedSkills];
  state.messages.push({
    role: "user",
    text,
    agent: state.activeAgent,
    skills: mountedSnapshot,
  });
  setChatMode(true);
  renderChatThread();

  promptInput.value = "";
  syncPromptMirror();

  try {
    const res = await api("/api/v1/workspace/run", {
      method: "POST",
      body: JSON.stringify({ prompt: text }),
    });
    await refreshAll();

    const orderId = (res.order && res.order.order_id) || (text.includes("2048") ? "ORD-2048" : "ORD-1024");
    const props = (state.commerce && state.commerce.proposals) || [];
    const matchingProposal = props.find((p) => p.order_id === orderId) || null;

    state.messages.push({
      role: "agent",
      agent: state.activeAgent,
      run_id: res.run_id,
      summary: res.summary,
      tool_trace: res.tool_trace || [],
      matchingProposal,
      raw: res,
    });
    renderChatThread();
  } catch (err) {
    toast(`Agent run failed: ${err.message}`);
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

/* 5) Slide-Over Glass Context Drawer Rendering (Plugins / Approvals / Automations / Sagas / Benchmarks) */
const contextDrawer = document.getElementById("context-drawer");
const drawerOverlay = document.getElementById("drawer-overlay");

function openContextDrawer(tab) {
  state.drawerTab = tab || state.drawerTab;
  document.getElementById("plugin-popover").hidden = true;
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
            <strong>${esc(cleanName)}</strong> ${badge(s.status || "ENABLED")}
            <div class="d-sub">${esc(s.description || "")}</div>
          </div>
          <div class="d-actions">
            <button type="button" class="act-btn ${mounted ? "primary" : ""}" data-act="toggle-skill" data-id="${esc(cleanName)}">
              ${mounted ? "Mounted ✓" : "Mount +"}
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
                : `<button type="button" class="act-btn" data-act="toggle-hook" data-id="${esc(h.hook_id)}" data-next="${nextAction}">${h.enabled ? "Disable" : "Enable"}</button>`
            }
          </div>
        </div>`;
      })
      .join("");

    body.innerHTML = `
      <div class="d-card">
        <div class="d-card-title"><span>Domain Skills &amp; Composer Plugins (${state.skills.length})</span></div>
        ${skillsRows}
      </div>
      <div class="d-card">
        <div class="d-card-title"><span>Lifecycle Security Hooks (${state.hooks.length})</span></div>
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
              <strong>${esc(p.saga_type)}</strong> · ${esc(p.order_id)} ${badge(p.status)}
              <div class="d-sub">${esc(p.proposal_id)} · Refund ${esc(p.estimated_refund_minor)} minor</div>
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
        .join("") || `<div class="d-sub">No proposals yet.</div>`;

    const orderRows = c.orders
      .map(
        (o) => `<div class="d-row">
          <div>
            <strong>${esc(o.order_id)}</strong> ${badge(o.status)}
            <div class="d-sub">Paid ${esc(o.paid_minor)} ${esc(o.currency)} · Address: ${esc(o.shipping_address_ref)}</div>
          </div>
          <div class="d-actions">
            <button type="button" class="act-btn" data-act="ask-order" data-order="${esc(o.order_id)}">Ask Agent →</button>
          </div>
        </div>`
      )
      .join("");

    body.innerHTML = `
      <div class="d-card">
        <div class="d-card-title"><span>Composite Saga Approvals (${c.proposals.length})</span></div>
        ${propRows}
      </div>
      <div class="d-card">
        <div class="d-card-title"><span>Orders (PII-Masked Shipping Addresses)</span></div>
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
            <div class="d-sub">${esc(item.trigger_type)} · Agent @${esc(item.target_agent)}</div>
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
        .join("") || `<div class="d-sub">No automation jobs triggered yet.</div>`;

    body.innerHTML = `
      <div class="d-card">
        <div class="d-card-title"><span>Autonomous Schedules &amp; Event Monitors (${a.automations.length})</span></div>
        ${autoRows}
      </div>
      <div class="d-card">
        <div class="d-card-title"><span>Persistent Fenced Job Queue (${a.jobs.length})</span></div>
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
          return `<div class="d-row">
            <div>
              <strong>${esc(s.saga_type)}</strong> · ${esc(s.order_id)} ${badge(s.execution_status)}
              <div class="d-sub">${esc(s.saga_id)} · Epoch ${esc(s.ownership_epoch)} · ${(s.steps || []).length} steps</div>
            </div>
            <div class="d-actions">
              <button type="button" class="act-btn" data-act="saga-reconcile" data-id="${esc(s.saga_id)}">${esc(t("reconcile"))}</button>
              <button type="button" class="act-btn" data-act="inspect" data-key="${esc(k)}">${esc(t("inspect"))}</button>
            </div>
          </div>`;
        })
        .join("") || `<div class="d-sub">No Sagas executed yet. Approve a proposal to run a live 5-DB Saga.</div>`;

    const invRows = c.inventory
      .map(
        (i) => `<div class="d-row">
          <div>
            <strong>${esc(i.sku_id)}</strong>
            <div class="d-sub">Total ${esc(i.total_stock)} · Available ${esc(i.available_stock)} · Reserved ${esc(i.reserved_stock)} · Allocated ${esc(i.allocated_stock)}</div>
          </div>
          ${badge("WAL_SYNC")}
        </div>`
      )
      .join("");

    body.innerHTML = `
      <div class="d-card">
        <div class="d-card-title"><span>Distributed Saga Ledger (${c.sagas.length})</span></div>
        ${sagaRows}
      </div>
      <div class="d-card">
        <div class="d-card-title"><span>Independent Inventory &amp; Refund Oracles (Refunds: ${c.refunds.length})</span></div>
        ${invRows}
      </div>
    `;
    return;
  }

  /* Benchmarks & Honest Readiness Matrix */
  const expRows =
    state.benchmarks
      .map((ex, idx) => {
        const k = storeInspectable(`exp-${idx}`, ex);
        return `<div class="d-row">
          <div>
            <strong>${esc(ex.experiment_id)}</strong> ${badge(ex.status || "COMPLETED")}
            <div class="d-sub">Split: ${esc(ex.split)} · Seed ${esc(ex.random_seed)}</div>
          </div>
          <div class="d-actions">
            <button type="button" class="act-btn" data-act="inspect-exp" data-id="${esc(ex.experiment_id)}" data-key="${esc(k)}">Metrics</button>
          </div>
        </div>`;
      })
      .join("") || `<div class="d-sub">No persisted benchmark manifests found.</div>`;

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
      <div class="d-card-title"><span>NexusBench P6.2 / P6.3 Formal Suites (${state.benchmarks.length})</span></div>
      ${expRows}
    </div>
    <div class="d-card">
      <div class="d-card-title"><span>Feature Readiness Matrix</span></div>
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
    state.drawerTab = tabBtn.dataset.drawerTab;
    renderDrawerBody();
    return;
  }

  const starter = e.target.closest("[data-starter]");
  if (starter) {
    promptInput.value = starter.dataset.starter;
    syncPromptMirror();
    submitPrompt();
    return;
  }

  const actEl = e.target.closest("[data-act]");
  if (!actEl) {
    /* Close plugin popover when clicking outside */
    const pop = document.getElementById("plugin-popover");
    if (!pop.hidden && !e.target.closest("#plugin-popover") && !e.target.closest("#btn-plugin-popover")) {
      pop.hidden = true;
    }
    return;
  }

  const act = actEl.dataset.act;
  try {
    if (act === "open-popover") {
      const pop = document.getElementById("plugin-popover");
      pop.hidden = !pop.hidden;
    } else if (act === "select-agent") {
      state.activeAgent = actEl.dataset.id;
      renderChrome();
      toast(`Active supervisor switched to @${state.activeAgent}`);
    } else if (act === "toggle-skill") {
      const sid = actEl.dataset.id;
      if (state.mountedSkills.has(sid)) state.mountedSkills.delete(sid);
      else state.mountedSkills.add(sid);
      const r = actEl.getBoundingClientRect();
      emitMatrixPulse(r.left + r.width / 2, r.top + r.height / 2, "cyan");
      renderChrome();
      if (!contextDrawer.hidden && state.drawerTab === "plugins") renderDrawerBody();
    } else if (act === "toggle-hook") {
      const hid = actEl.dataset.id;
      const next = actEl.dataset.next;
      await api(`/api/v1/studio/hooks/${encodeURIComponent(hid)}/${next}`, { method: "POST" });
      toast(`Hook ${hid} -> ${next}`);
      await refreshAll();
    } else if (act === "approve-proposal") {
      const pid = actEl.dataset.id;
      const r = actEl.getBoundingClientRect();
      emitMatrixPulse(r.left + r.width / 2, r.top + r.height / 2, "emerald");
      const res = await api(`/api/v1/commerce/proposals/${pid}/approve`, { method: "POST" });
      toast(`Saga executed: ${res.saga.execution_status}`);
      await refreshAll();
      if (state.inChat) {
        state.messages.push({
          role: "agent",
          agent: state.activeAgent,
          run_id: res.saga.saga_id,
          summary: `Approved proposal ${pid}. Distributed Saga ${res.saga.saga_id} finished with status ${res.saga.execution_status} (Epoch ${res.saga.ownership_epoch}).`,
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
      toast(`Proposal ${pid} rejected`);
      await refreshAll();
    } else if (act === "ask-order") {
      const oid = actEl.dataset.order;
      closeContextDrawer();
      promptInput.value = `Investigate ${oid} eligibility, stock, and active Sagas.`;
      syncPromptMirror();
      submitPrompt();
    } else if (act === "auto-enable") {
      await api(`/api/v1/automations/${actEl.dataset.id}/enable`, { method: "POST" });
      toast("Automation granted & enabled");
      await refreshAll();
    } else if (act === "auto-pause") {
      await api(`/api/v1/automations/${actEl.dataset.id}/pause`, { method: "POST" });
      toast("Automation paused");
      await refreshAll();
    } else if (act === "auto-run") {
      const r = await api(`/api/v1/automations/${actEl.dataset.id}/run`, {
        method: "POST",
        body: JSON.stringify({ idempotency_key: `manual-${Date.now()}` }),
      });
      toast(r.deduplicated ? "Deduplicated duplicate trigger" : `Job queued: ${r.job.job_id}`);
      await refreshAll();
    } else if (act === "saga-reconcile") {
      const r = await api(`/api/v1/commerce/sagas/${actEl.dataset.id}/reconcile`, { method: "POST" });
      toast(`Reconciled: ${r.execution_status}`);
      await refreshAll();
    } else if (act === "inspect") {
      const obj = state.inspectorMap.get(actEl.dataset.key) || {};
      openJsonModal("Structured Record Inspector", obj);
    } else if (act === "inspect-exp") {
      const eid = actEl.dataset.id;
      const full = await api(`/api/v1/benchmarks/experiments/${encodeURIComponent(eid)}`);
      openJsonModal(`Experiment: ${eid}`, full);
    }
  } catch (err) {
    toast(err.message);
  }
});

/* Topbar & Modal Controls */
document.getElementById("btn-plugin-popover").addEventListener("click", () => {
  const pop = document.getElementById("plugin-popover");
  pop.hidden = !pop.hidden;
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
  state.lang = state.lang === "en" ? "zh" : "en";
  renderChrome();
  if (!contextDrawer.hidden) renderDrawerBody();
});

document.getElementById("btn-new-chat").addEventListener("click", () => {
  state.messages = [];
  setChatMode(false);
  closeContextDrawer();
  promptInput.focus();
});
document.getElementById("brand-reset").addEventListener("click", (e) => {
  e.preventDefault();
  setChatMode(false);
  closeContextDrawer();
});
document.getElementById("btn-back-cover").addEventListener("click", () => setChatMode(false));
document.getElementById("btn-clear-thread").addEventListener("click", () => {
  state.messages = [];
  setChatMode(false);
});

const burgerBtn = document.getElementById("btn-burger");
const mobilePanel = document.getElementById("mobile-panel");
burgerBtn.addEventListener("click", () => {
  const nextOpen = mobilePanel.hidden;
  mobilePanel.hidden = !nextOpen;
  burgerBtn.setAttribute("aria-expanded", String(nextOpen));
  burgerBtn.setAttribute("aria-label", nextOpen ? "Close menu" : "Open menu");
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    document.getElementById("json-modal").hidden = true;
    document.getElementById("plugin-popover").hidden = true;
    mobilePanel.hidden = true;
    closeContextDrawer();
  }
});

/* 7) 60fps Procedural Interactive Dot-Matrix Wave & Signal Pulse Canvas (Unified with Landing Page) */
const matrixPulses = [];

function emitMatrixPulse(x, y, palette = "emerald") {
  matrixPulses.push({
    x,
    y,
    born: performance.now(),
    palette,
  });
  if (matrixPulses.length > 6) matrixPulses.shift();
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
    const t = now * 0.001;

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

    /* Prune finished shockwave pulses */
    for (let i = matrixPulses.length - 1; i >= 0; i--) {
      if (now - matrixPulses[i].born > 1650) matrixPulses.splice(i, 1);
    }

    const spacing = 24;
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

        /* Sculptural 3D harmonic wave topography (echoing Landing dot-matrix wave) */
        const wave1 = Math.sin(nx * 4.6 + t * 0.85) * Math.cos(ny * 3.8 - t * 0.65);
        const wave2 = Math.sin((nx * 1.1 - ny * 1.3) * 5.2 + t * 1.05) * 0.55;
        const crest = (wave1 + wave2 + 1.55) / 3.1; // 0..1

        let dx = 0;
        let dy = Math.sin(nx * 4.2 + t * 0.9) * 2.2;
        let hoverBoost = 0;

        /* Cursor proximity lens */
        const pdx = baseX - pointer.x;
        const pdy = baseY - pointer.y;
        const pDistSq = pdx * pdx + pdy * pdy;
        if (pDistSq < 34000) {
          const pDist = Math.sqrt(pDistSq) || 1;
          const falloff = 1 - pDist / 184;
          hoverBoost = falloff * falloff;
          dx += (pdx / pDist) * hoverBoost * 4.2;
          dy += (pdy / pDist) * hoverBoost * 4.2;
        }

        /* Active execution shockwave rings */
        let pulseBoost = 0;
        let pulseCyan = false;
        for (let p = 0; p < matrixPulses.length; p++) {
          const mp = matrixPulses[p];
          const age = (now - mp.born) * 0.001;
          const radius = age * 540;
          const dist = Math.hypot(baseX - mp.x, baseY - mp.y);
          const ringDelta = Math.abs(dist - radius);
          if (ringDelta < 46) {
            const local = (1 - ringDelta / 46) * Math.max(0, 1 - age / 1.65);
            if (local > pulseBoost) {
              pulseBoost = local;
              pulseCyan = mp.palette === "cyan";
            }
          }
        }

        const x = baseX + dx;
        const y = baseY + dy;
        const energy = Math.min(1, crest * 0.55 + hoverBoost * 0.85 + pulseBoost);
        const radius = 0.85 + energy * 1.45;

        if (pulseBoost > 0.16 || hoverBoost > 0.18) {
          const alpha = Math.min(0.92, 0.22 + energy * 0.72);
          ctx.fillStyle = pulseCyan
            ? `rgba(56, 189, 248, ${alpha.toFixed(3)})`
            : `rgba(16, 185, 129, ${alpha.toFixed(3)})`;
        } else if (crest > 0.76) {
          const alpha = 0.16 + (crest - 0.76) * 0.9;
          ctx.fillStyle = `rgba(16, 185, 129, ${alpha.toFixed(3)})`;
        } else {
          const alpha = 0.07 + crest * 0.16;
          ctx.fillStyle = `rgba(203, 213, 225, ${alpha.toFixed(3)})`;
        }

        /* Crisp square pixel dots on high crests to echo Bubbledot / Geist Pixel aesthetic */
        if (energy > 0.62) {
          const s = radius * 1.75;
          ctx.fillRect(x - s * 0.5, y - s * 0.5, s, s);
        } else {
          ctx.beginPath();
          ctx.arc(x, y, radius, 0, Math.PI * 2);
          ctx.fill();
        }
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
setTimeout(() => {
  emitMatrixPulse(window.innerWidth * 0.5, window.innerHeight * 0.48, "emerald");
}, 520);
