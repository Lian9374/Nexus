/* Nexus Platform v1.0 — Live Data-Driven SPA (Business Workspace + Developer Control Plane) */

const I18N = {
  en: {
    mode_business: "Business",
    mode_developer: "Control Plane",
    mode_business_full: "Business Workspace",
    mode_developer_full: "Developer Control Plane",
    refresh: "Refresh",
    nav_workspace: "Agent Workspace",
    nav_commerce: "Commerce & Approvals",
    nav_automation: "Automation Center",
    nav_sagas: "Saga & Transactions",
    nav_studio: "Agent Studio",
    nav_readiness: "Readiness Matrix",
    run_btn: "Run Investigation",
    prompt_placeholder: "Ask Nexus to investigate ORD-1024 or ORD-2048...",
    approve_exec: "Approve & Execute Saga",
    reconcile: "Reconcile",
    enable: "Enable",
    pause: "Pause",
    trigger_run: "Run Now",
    inspect: "Inspect",
    locked_core: "Core Locked",
  },
  zh: {
    mode_business: "业务工作台",
    mode_developer: "开发控制台",
    mode_business_full: "企业业务工作台",
    mode_developer_full: "开发者控制平面",
    refresh: "刷新",
    nav_workspace: "智能体工作台",
    nav_commerce: "电商与审批中心",
    nav_automation: "自动化中心",
    nav_sagas: "Saga 与事务追踪",
    nav_studio: "Agent 开发工作室",
    nav_readiness: "能力就绪矩阵",
    run_btn: "发起调查",
    prompt_placeholder: "输入业务问题，例如调查 ORD-1024 或 ORD-2048...",
    approve_exec: "批准并执行 Saga",
    reconcile: "核对恢复",
    enable: "启用",
    pause: "暂停",
    trigger_run: "立即运行",
    inspect: "详情",
    locked_core: "核心锁定",
  },
};

const NAV_BY_MODE = {
  business: [
    { id: "workspace", key: "nav_workspace" },
    { id: "commerce", key: "nav_commerce" },
    { id: "automation", key: "nav_automation" },
  ],
  developer: [
    { id: "sagas", key: "nav_sagas" },
    { id: "studio", key: "nav_studio" },
    { id: "readiness", key: "nav_readiness" },
  ],
};

const state = {
  lang: "en",
  mode: "business",
  view: "workspace",
  commerce: null,
  automations: null,
  runs: [],
  agents: [],
  skills: [],
  hooks: [],
  mcp: null,
  readiness: [],
};

const t = (k) => (I18N[state.lang] && I18N[state.lang][k]) || k;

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
  setTimeout(() => el.remove(), 3500);
}

function openDrawer(title, obj) {
  document.getElementById("drawer-title").textContent = title;
  document.getElementById("drawer-body").textContent = JSON.stringify(obj, null, 2);
  document.getElementById("drawer").classList.remove("hidden");
}

function badgeClass(status) {
  const s = String(status || "").toUpperCase();
  if (["COMPLETED", "CONFIRMED", "APPROVED", "ENABLED", "READY", "EXCHANGED", "SUCCESS"].includes(s)) return "badge-ok";
  if (["UNKNOWN", "WAITING_FOR_RECONCILIATION", "WAITING_FOR_APPROVAL", "PENDING_APPROVAL", "PAUSED", "COMPENSATED", "NOT_INTEGRATED"].includes(s)) return "badge-warn";
  if (["FAILED", "CANCELLED", "MANUAL_REVIEW_REQUIRED", "DISABLED"].includes(s)) return "badge-err";
  return "badge-info";
}

function badge(status) {
  return `<span class="badge ${badgeClass(status)}">${status}</span>`;
}

async function refreshAll() {
  try {
    const [comm, auto, runs, agents, skills, hooks, mcp, ready] = await Promise.all([
      api("/api/v1/commerce/overview"),
      api("/api/v1/automations"),
      api("/api/v1/workspace/runs"),
      api("/api/v1/studio/agents"),
      api("/api/v1/studio/skills"),
      api("/api/v1/studio/hooks"),
      api("/api/v1/studio/mcp"),
      api("/api/v1/studio/readiness"),
    ]);
    state.commerce = comm;
    state.automations = auto;
    state.runs = runs.items || [];
    state.agents = agents.items || [];
    state.skills = skills.items || [];
    state.hooks = hooks.items || [];
    state.mcp = mcp;
    state.readiness = ready.items || [];
    render();
  } catch (err) {
    toast(`Load failed: ${err.message}`);
  }
}

function renderNav() {
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    el.textContent = t(el.getAttribute("data-i18n"));
  });
  document.getElementById("mode-business").classList.toggle("active", state.mode === "business");
  document.getElementById("mode-developer").classList.toggle("active", state.mode === "developer");
  document.getElementById("crumb-mode").textContent =
    state.mode === "business" ? t("mode_business_full") : t("mode_developer_full");

  const list = document.getElementById("nav-list");
  const items = NAV_BY_MODE[state.mode];
  if (!items.some((i) => i.id === state.view)) state.view = items[0].id;
  list.innerHTML = items
    .map(
      (item) =>
        `<button class="nav-item ${state.view === item.id ? "active" : ""}" data-view="${item.id}">${t(item.key)}</button>`
    )
    .join("");
  const activeItem = items.find((i) => i.id === state.view);
  document.getElementById("crumb-view").textContent = activeItem ? t(activeItem.key) : "";

  list.querySelectorAll(".nav-item").forEach((btn) => {
    btn.onclick = () => {
      state.view = btn.getAttribute("data-view");
      render();
    };
  });
}

function renderWorkspace(root) {
  const c = state.commerce || { orders: [], proposals: [], sagas: [], refunds: [] };
  root.innerHTML = `
    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-label">Orders</div><div class="kpi-value">${c.orders.length}</div></div>
      <div class="kpi-card"><div class="kpi-label">Pending Proposals</div><div class="kpi-value">${c.proposals.filter((p) => p.status === "PENDING_APPROVAL").length}</div></div>
      <div class="kpi-card"><div class="kpi-label">Sagas</div><div class="kpi-value">${c.sagas.length}</div></div>
      <div class="kpi-card"><div class="kpi-label">Sandbox Refunds</div><div class="kpi-value">${c.refunds.length}</div></div>
    </div>
    <div class="panel">
      <div class="panel-header"><h2 class="panel-title">${t("nav_workspace")}</h2></div>
      <div class="input-row">
        <input id="ws-prompt" class="input" placeholder="${t("prompt_placeholder")}" value="Investigate ORD-1024 exchange eligibility and stock" />
        <button id="ws-run" class="btn btn-primary">${t("run_btn")}</button>
      </div>
      <div id="ws-runs">
        ${state.runs
          .map(
            (r) => `
          <div class="tool-card">
            <div class="panel-header">
              <strong>${r.run_id}</strong>
              <span class="muted">${r.created_at}</span>
            </div>
            <div style="margin-bottom:8px;">${r.summary}</div>
            <div class="saga-flow">
              ${(r.tool_trace || []).map((tc) => `<span class="badge badge-ok">${tc.tool} (${tc.evidence_ref})</span>`).join("")}
            </div>
          </div>`
          )
          .join("") || `<div class="muted">No runs yet. Submit an investigation above.</div>`}
      </div>
    </div>
  `;
  document.getElementById("ws-run").onclick = async () => {
    const prompt = document.getElementById("ws-prompt").value.trim();
    if (!prompt) return;
    try {
      await api("/api/v1/workspace/run", { method: "POST", body: JSON.stringify({ prompt }) });
      toast("Investigation completed");
      await refreshAll();
    } catch (e) {
      toast(e.message);
    }
  };
}

function renderCommerce(root) {
  const c = state.commerce || { orders: [], proposals: [], inventory: [], refunds: [] };
  root.innerHTML = `
    <div class="panel">
      <div class="panel-header"><h2 class="panel-title">Approval Center (Composite Proposals)</h2></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Proposal</th><th>Type</th><th>Order</th><th>Refund (minor)</th><th>Status</th><th>Action</th></tr></thead>
          <tbody>
            ${c.proposals
              .map(
                (p) => `<tr>
                <td>${p.proposal_id}</td>
                <td>${p.saga_type}</td>
                <td>${p.order_id}</td>
                <td>${p.estimated_refund_minor}</td>
                <td>${badge(p.status)}</td>
                <td>
                  ${
                    p.status === "PENDING_APPROVAL"
                      ? `<button class="btn btn-primary btn-sm" data-approve="${p.proposal_id}">${t("approve_exec")}</button>`
                      : `<button class="btn btn-sm" data-inspect-prop="${p.proposal_id}">${t("inspect")}</button>`
                  }
                </td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </div>
    <div class="panel">
      <div class="panel-header"><h2 class="panel-title">Orders (PII-Masked Shipping Addresses) & Inventory</h2></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Order</th><th>Status</th><th>Paid (minor)</th><th>Refunded</th><th>Address (Redacted)</th></tr></thead>
          <tbody>
            ${c.orders
              .map(
                (o) => `<tr><td>${o.order_id}</td><td>${badge(o.status)}</td><td>${o.paid_minor}</td><td>${o.refunded_minor}</td><td class="muted">${o.shipping_address_ref}</td></tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
  root.querySelectorAll("[data-approve]").forEach((btn) => {
    btn.onclick = async () => {
      try {
        const res = await api(`/api/v1/commerce/proposals/${btn.getAttribute("data-approve")}/approve`, { method: "POST" });
        toast(`Saga ${res.saga.saga_id}: ${res.saga.execution_status}`);
        await refreshAll();
      } catch (e) {
        toast(e.message);
      }
    };
  });
  root.querySelectorAll("[data-inspect-prop]").forEach((btn) => {
    btn.onclick = () => {
      const found = c.proposals.find((p) => p.proposal_id === btn.getAttribute("data-inspect-prop"));
      if (found) openDrawer(found.proposal_id, found);
    };
  });
}

function renderAutomation(root) {
  const a = state.automations || { automations: [], jobs: [] };
  root.innerHTML = `
    <div class="panel">
      <div class="panel-header"><h2 class="panel-title">Automation Registry</h2></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>ID</th><th>Trigger</th><th>Auth Mode</th><th>Status</th><th>Actions</th></tr></thead>
          <tbody>
            ${a.automations
              .map(
                (item) => `<tr>
                <td><strong>${item.automation_id}</strong></td>
                <td>${item.trigger_type}</td>
                <td>${item.auth_mode}</td>
                <td>${badge(item.status)}</td>
                <td>
                  <button class="btn btn-sm" data-auto-act="enable" data-id="${item.automation_id}">${t("enable")}</button>
                  <button class="btn btn-sm" data-auto-act="pause" data-id="${item.automation_id}">${t("pause")}</button>
                  <button class="btn btn-primary btn-sm" data-auto-act="run" data-id="${item.automation_id}">${t("trigger_run")}</button>
                </td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </div>
    <div class="panel">
      <div class="panel-header"><h2 class="panel-title">Automation Jobs (${a.jobs.length})</h2></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Job ID</th><th>Automation</th><th>Status</th><th>Epoch</th><th>Created</th></tr></thead>
          <tbody>
            ${a.jobs
              .map(
                (j) => `<tr><td>${j.job_id}</td><td>${j.automation_id}</td><td>${badge(j.status)}</td><td>${j.ownership_epoch}</td><td class="muted">${j.created_at}</td></tr>`
              )
              .join("") || `<tr><td colspan="5" class="muted">No automation jobs triggered yet.</td></tr>`}
          </tbody>
        </table>
      </div>
    </div>
  `;
  root.querySelectorAll("[data-auto-act]").forEach((btn) => {
    btn.onclick = async () => {
      const act = btn.getAttribute("data-auto-act");
      const id = btn.getAttribute("data-id");
      try {
        await api(`/api/v1/automations/${id}/${act}`, { method: "POST", body: "{}" });
        toast(`Automation ${id}: ${act}`);
        await refreshAll();
      } catch (e) {
        toast(e.message);
      }
    };
  });
}

function renderSagas(root) {
  const c = state.commerce || { sagas: [], inventory: [], refunds: [] };
  root.innerHTML = `
    <div class="panel">
      <div class="panel-header"><h2 class="panel-title">Saga & Transaction Explorer (${c.sagas.length})</h2></div>
      ${c.sagas
        .map(
          (s) => `
        <div class="tool-card">
          <div class="panel-header">
            <div><strong>${s.saga_id}</strong> · ${s.saga_type} · ${s.order_id} · ${badge(s.execution_status)}</div>
            <div>
              ${s.execution_status === "WAITING_FOR_RECONCILIATION" ? `<button class="btn btn-primary btn-sm" data-rec="${s.saga_id}">${t("reconcile")}</button>` : ""}
              <button class="btn btn-sm" data-inspect-saga="${s.saga_id}">${t("inspect")}</button>
            </div>
          </div>
          <div class="saga-flow">
            ${s.steps
              .map(
                (st, idx) =>
                  `${idx > 0 ? `<span class="saga-arrow">→</span>` : ""}
                  <div class="saga-node">
                    <div style="font-weight:600;">${st.step_key}</div>
                    <div class="muted">${st.operation_type}</div>
                    <div style="margin-top:4px;">${badge(st.step_status)}</div>
                  </div>`
              )
              .join("")}
          </div>
        </div>`
        )
        .join("") || `<div class="muted">No Saga instances yet. Approve a proposal in Business Workspace to observe live Saga orchestration.</div>`}
    </div>
    <div class="panel">
      <div class="panel-header"><h2 class="panel-title">Independent Inventory & Payment Sandbox Oracles</h2></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>SKU</th><th>Total</th><th>Available</th><th>Reserved</th><th>Allocated</th></tr></thead>
          <tbody>
            ${c.inventory.map((i) => `<tr><td>${i.sku_id}</td><td>${i.total_stock}</td><td>${i.available_stock}</td><td>${i.reserved_stock}</td><td>${i.allocated_stock}</td></tr>`).join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
  root.querySelectorAll("[data-inspect-saga]").forEach((btn) => {
    btn.onclick = () => {
      const found = c.sagas.find((s) => s.saga_id === btn.getAttribute("data-inspect-saga"));
      if (found) openDrawer(found.saga_id, found);
    };
  });
  root.querySelectorAll("[data-rec]").forEach((btn) => {
    btn.onclick = async () => {
      try {
        await api(`/api/v1/commerce/sagas/${btn.getAttribute("data-rec")}/reconcile`, { method: "POST" });
        toast("Reconciliation executed");
        await refreshAll();
      } catch (e) {
        toast(e.message);
      }
    };
  });
}

function renderStudio(root) {
  root.innerHTML = `
    <div class="panel">
      <div class="panel-header"><h2 class="panel-title">Built-in Agent Team (${state.agents.length})</h2></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Agent ID</th><th>Model</th><th>Read-Only</th><th>Delegation</th><th>Skills</th></tr></thead>
          <tbody>
            ${state.agents
              .map(
                (a) => `<tr><td><strong>${a.agent_id}</strong></td><td>${a.model_reference}</td><td>${badge(a.read_only ? "READ_ONLY" : "SUPERVISOR")}</td><td>${a.delegation_enabled ? "Yes" : "No"}</td><td class="muted">${(a.allowed_skills || []).join(", ")}</td></tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </div>
    <div class="panel">
      <div class="panel-header"><h2 class="panel-title">Skills (${state.skills.length}) & Lifecycle Hooks (${state.hooks.length})</h2></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Hook ID</th><th>Tier</th><th>Failure Policy</th><th>Status</th><th>Control</th></tr></thead>
          <tbody>
            ${state.hooks
              .map(
                (h) => `<tr>
                <td><strong>${h.hook_id}</strong></td>
                <td>${h.trust_tier}</td>
                <td>${h.failure_policy}</td>
                <td>${badge(h.enabled ? "ENABLED" : "DISABLED")}</td>
                <td>
                  ${
                    h.disableable
                      ? `<button class="btn btn-sm" data-hook="${h.hook_id}" data-hook-act="${h.enabled ? "disable" : "enable"}">${h.enabled ? "Disable" : "Enable"}</button>`
                      : `<span class="badge badge-warn">${t("locked_core")}</span>`
                  }
                </td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
  root.querySelectorAll("[data-hook]").forEach((btn) => {
    btn.onclick = async () => {
      try {
        await api(`/api/v1/studio/hooks/${btn.getAttribute("data-hook")}/${btn.getAttribute("data-hook-act")}`, { method: "POST" });
        toast("Hook updated");
        await refreshAll();
      } catch (e) {
        toast(e.message);
      }
    };
  });
}

function renderReadiness(root) {
  root.innerHTML = `
    <div class="panel">
      <div class="panel-header"><h2 class="panel-title">Feature Readiness Matrix (Honest Integration Status)</h2></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Feature</th><th>Backend</th><th>API</th><th>Frontend</th><th>Owner</th><th>Known Limitations</th></tr></thead>
          <tbody>
            ${state.readiness
              .map(
                (r) => `<tr>
                <td><strong>${r.feature}</strong></td>
                <td>${badge(r.backend)}</td>
                <td>${badge(r.api)}</td>
                <td>${badge(r.frontend)}</td>
                <td>${r.owner}</td>
                <td class="muted">${r.limitations}</td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

function render() {
  renderNav();
  const root = document.getElementById("content");
  if (state.view === "workspace") renderWorkspace(root);
  else if (state.view === "commerce") renderCommerce(root);
  else if (state.view === "automation") renderAutomation(root);
  else if (state.view === "sagas") renderSagas(root);
  else if (state.view === "studio") renderStudio(root);
  else renderReadiness(root);
}

document.getElementById("mode-business").onclick = () => {
  state.mode = "business";
  state.view = "workspace";
  render();
};
document.getElementById("mode-developer").onclick = () => {
  state.mode = "developer";
  state.view = "sagas";
  render();
};
document.getElementById("btn-refresh").onclick = () => refreshAll();
document.getElementById("btn-lang").onclick = () => {
  state.lang = state.lang === "en" ? "zh" : "en";
  render();
};
document.getElementById("btn-theme").onclick = () => {
  const cur = document.documentElement.getAttribute("data-theme");
  document.documentElement.setAttribute("data-theme", cur === "dark" ? "light" : "dark");
};
document.getElementById("drawer-close").onclick = () => {
  document.getElementById("drawer").classList.add("hidden");
};

refreshAll();
