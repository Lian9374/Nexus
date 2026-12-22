/* Nexus Platform v1.0 — Minimal 640px Agent Studio, Skill Mounter & Live Workspace */

const I18N = {
  en: {
    workspace_label: "Business Workspace",
    control_label: "Developer Control Plane",
    hl_1: "Nexus Studio",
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
    st_2_title: "ORD-2048 Cancel",
    st_2_desc: "Verify shipment & refund",
    st_3_title: "Saga & Inventory",
    st_3_desc: "Audit active transactions",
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
  },
  zh: {
    workspace_label: "企业业务工作台 (Business Workspace)",
    control_label: "开发者控制平面",
    hl_1: "NEXUS 工作台",
    nav_commerce: "审批",
    nav_automation: "自动化",
    nav_sagas: "Saga",
    nav_readiness: "评测",
    new_session: "新对话",
    back_cover: "返回",
    clear_chat: "重置",
    plugins_btn: "技能",
    mount_title: "智能体与挂载技能",
    all_extensions: "钩子与扩展 →",
    active_agent: "主控智能体",
    domain_skills: "领域技能",
    st_1_title: "ORD-1024 换货核查",
    st_1_desc: "检查库存与换货提案",
    st_2_title: "ORD-2048 取消核查",
    st_2_desc: "核验发货与退款安全",
    st_3_title: "Saga 与库存总览",
    st_3_desc: "审计进行中事务与审批",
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
  },
};

const state = {
  lang: "en",
  inChat: false,
  drawerTab: "commerce",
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
  llm: { mode: "offline", provider: "offline", model: "deterministic-sandbox" },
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
  setTimeout(() => el.remove(), 3200);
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
    }, 16);
  }, 560);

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
    state.commerce = comm;
    state.automations = auto;
    state.agents = agents.items || [];
    state.skills = skills.items || [];
    state.hooks = hooks.items || [];
    state.mcp = mcp;
    state.readiness = ready.items || [];
    state.datasetInfo = ds;
    state.benchmarks = exps.items || [];
    state.llm = llm || state.llm;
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

  const pendingCount = pendingProposals().length;
  document.getElementById("nav-approval-count").textContent = String(pendingCount);

  const skillCount = state.mountedSkills.size;
  document.getElementById("composer-agent-name").textContent = state.activeAgent;
  document.getElementById("mounted-badge").textContent = String(skillCount);
  document.getElementById("active-agent-label").textContent = state.activeAgent;
  document.getElementById("mounted-count-label").textContent =
    state.lang === "zh" ? `${skillCount} 项技能` : `${skillCount} skills`;

  renderPluginPopover();
}

function renderPluginPopover() {
  const agentsEl = document.getElementById("popover-agents");
  const skillsEl = document.getElementById("popover-skills");

  agentsEl.innerHTML = state.agents
    .map((a) => {
      const id = a.agent_id || a.name;
      const active = id === state.activeAgent ? "active" : "";
      return `<button type="button" class="agent-choice ${active}" data-act="select-agent" data-id="${esc(id)}">${esc(id)}</button>`;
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

function togglePluginPopover(forceState) {
  const pop = document.getElementById("plugin-popover");
  const btn = document.getElementById("btn-plugin-popover");
  const nextHidden = typeof forceState === "boolean" ? !forceState : !pop.hidden;
  pop.hidden = nextHidden;
  btn.setAttribute("aria-expanded", String(!nextHidden));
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
            <span class="mini-tag">${esc(m.agent)}</span>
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

      const llmLabel =
        m.llm && m.llm.mode === "live"
          ? ` · ${esc(m.llm.model)} (${esc(m.llm.input_tokens || 0)}→${esc(m.llm.output_tokens || 0)} tok)`
          : "";
      return `<div class="msg-agent">
        <div class="agent-head">
          <span><strong>${esc(m.agent)}</strong> · Run ${esc(m.run_id)}${llmLabel}</span>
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
  setChatMode(true);
  renderChatThread();

  promptInput.value = "";
  syncPromptMirror();

  try {
    const res = await api("/api/v1/workspace/run", {
      method: "POST",
      body: JSON.stringify({
        prompt: text,
        agent_id: state.activeAgent,
        skills: mountedSnapshot,
      }),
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
      llm: res.llm || null,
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

/* 5) Slide-Over Glass Context Drawer Rendering (Approvals / Automations / Sagas / Skills / Benchmarks) */
const contextDrawer = document.getElementById("context-drawer");
const drawerOverlay = document.getElementById("drawer-overlay");

function openContextDrawer(tab) {
  state.drawerTab = tab || state.drawerTab;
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
        <div class="d-card-title"><span>Domain Skills (${state.skills.length})</span></div>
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
            <div class="d-sub">${esc(item.trigger_type)} · Agent ${esc(item.target_agent)}</div>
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
        <div class="d-card-title"><span>Inventory &amp; Refund Oracles (Refunds: ${c.refunds.length})</span></div>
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
      state.activeAgent = actEl.dataset.id;
      renderChrome();
      toast(`Supervisor switched to ${state.activeAgent}`);
    } else if (act === "toggle-skill") {
      const sid = actEl.dataset.id;
      if (state.mountedSkills.has(sid)) state.mountedSkills.delete(sid);
      else state.mountedSkills.add(sid);
      const r = actEl.getBoundingClientRect();
      emitMatrixPulse(r.left + r.width / 2, r.top + r.height / 2);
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
      emitMatrixPulse(r.left + r.width / 2, r.top + r.height / 2);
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
