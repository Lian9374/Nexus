# Nexus Enterprise Web Platform & Agent Control Plane (P5.3)

## 1. Architecture

```text
Browser (web/ — Dark/Light Design System + EN/中文 i18n)
   ├── Business Workspace (Agent Workspace, Commerce & Approvals, Automation Center)
   └── Developer Control Plane (Saga & Transaction Explorer, Agent Studio, Readiness Matrix)
          ↓  (HTTPS/HTTP JSON + X-Nexus-Tenant / X-Nexus-Actor / X-Nexus-Role)
Unified Platform BFF (src/nexus/platform/bff.py)
   ├── Harness Registries (Agents, Skills, Hooks, MCP, Plugins)
   ├── Automation Engine (Registry, Scheduler, Store)
   └── Commerce Platform v1.0 (SagaCoordinator + Independent Inventory/Fulfillment/Payment/Order DBs)
```

## 2. Launching Locally (Windows PowerShell)

```powershell
Set-Location 'C:\Users\zhour\Documents\ChatGPT\作品\Nexus'
.venv-foundation\Scripts\python.exe -m nexus.platform.bff --host 127.0.0.1 --port 8090
```

Then open `http://127.0.0.1:8090` in your browser.

## 3. Security & Honesty Boundaries

- Frontend NEVER connects directly to SQLite, PostgreSQL, or private Payment/Inventory/Fulfillment admin internals.
- Shipping addresses are PII-redacted (`****`) on all overview/order API responses.
- Hook toggles require `X-Nexus-Role: developer_admin`; non-disableable core security hooks (`core:tool-risk`, `core:transaction-state`) return `403 FORBIDDEN` even for admins.
- Unintegrated collaborator modules (Knowledge RAG, Chaos Lab, NexusBench, Agent Debugger) are explicitly reported as `NOT_INTEGRATED` in the live Readiness Matrix.
