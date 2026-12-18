"""P5.1.19 Automation REST API (/v1/automations & /v1/automation-jobs) for P5.3 Web Console."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from .engine import AutomationRegistry, AutomationScheduler, AutomationSecurityError
from .store import AutomationStore


class RunningAutomationAPI:
    """Background HTTP server exposing tenant-isolated /v1/automations & /v1/automation-jobs."""

    def __init__(
        self,
        store: AutomationStore,
        registry: AutomationRegistry,
        scheduler: AutomationScheduler,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
    ) -> None:
        self.store = store
        self.registry = registry
        self.scheduler = scheduler

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return

            def _send(self, code: int, payload: Any) -> None:
                encoded = json.dumps(payload, ensure_ascii=False).encode("utf8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def _tenant_actor(self) -> tuple[str, str] | None:
                tenant = (self.headers.get("X-Nexus-Tenant") or "").strip()
                actor = (self.headers.get("X-Nexus-Actor") or "").strip()
                if not tenant or not actor:
                    self._send(401, {"error": "AUTHENTICATION_REQUIRED"})
                    return None
                return tenant, actor

            def _read_json(self) -> dict[str, Any]:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0:
                    return {}
                raw = self.rfile.read(length)
                val = json.loads(raw.decode("utf8"))
                return val if isinstance(val, dict) else {}

            def do_GET(self) -> None:
                auth = self._tenant_actor()
                if auth is None:
                    return
                tenant, _ = auth
                parts = [p for p in urlsplit(self.path).path.split("/") if p]
                if parts == ["v1", "automations"]:
                    items = [a.to_summary_dict() for a in registry.list(tenant_id=tenant)]
                    self._send(200, {"items": items, "count": len(items)})
                    return
                if len(parts) == 3 and parts[:2] == ["v1", "automations"]:
                    defn = registry.get(parts[2])
                    if defn is None or defn.tenant_id != tenant:
                        self._send(404, {"error": "AUTOMATION_NOT_FOUND"})
                        return
                    self._send(200, defn.to_summary_dict())
                    return
                if len(parts) == 4 and parts[:2] == ["v1", "automations"] and parts[3] == "jobs":
                    jobs = [
                        j.to_dict()
                        for j in store.list_jobs(tenant_id=tenant, automation_id=parts[2])
                    ]
                    self._send(200, {"items": jobs, "count": len(jobs)})
                    return
                if len(parts) == 3 and parts[:2] == ["v1", "automation-jobs"]:
                    job = store.get_job(parts[2])
                    if job is None or job.tenant_id != tenant:
                        self._send(404, {"error": "JOB_NOT_FOUND"})
                        return
                    self._send(200, job.to_dict())
                    return
                if len(parts) == 4 and parts[:2] == ["v1", "automation-jobs"] and parts[3] == "report":
                    job = store.get_job(parts[2])
                    if job is None or job.tenant_id != tenant:
                        self._send(404, {"error": "JOB_NOT_FOUND"})
                        return
                    rep = store.get_report(parts[2])
                    if rep is None:
                        self._send(404, {"error": "REPORT_NOT_READY"})
                        return
                    self._send(200, rep)
                    return
                if len(parts) == 4 and parts[:2] == ["v1", "automation-jobs"] and parts[3] == "events":
                    job = store.get_job(parts[2])
                    if job is None or job.tenant_id != tenant:
                        self._send(404, {"error": "JOB_NOT_FOUND"})
                        return
                    self._send(200, {"items": store.job_events(parts[2])})
                    return
                self._send(404, {"error": "NOT_FOUND"})

            def do_POST(self) -> None:
                auth = self._tenant_actor()
                if auth is None:
                    return
                tenant, _ = auth
                parts = [p for p in urlsplit(self.path).path.split("/") if p]
                body = self._read_json()
                try:
                    if len(parts) == 4 and parts[:2] == ["v1", "automations"]:
                        aid, action = parts[2], parts[3]
                        defn = registry.get(aid)
                        if defn is None or defn.tenant_id != tenant:
                            self._send(404, {"error": "AUTOMATION_NOT_FOUND"})
                            return
                        if action == "enable":
                            self._send(200, registry.enable(aid).to_summary_dict())
                            return
                        if action == "pause":
                            self._send(200, registry.pause(aid).to_summary_dict())
                            return
                        if action == "run":
                            idem = (
                                self.headers.get("Idempotency-Key")
                                or str(body.get("idempotency_key", ""))
                                or uuid4().hex
                            )
                            job = scheduler.trigger_manual(
                                aid,
                                idempotency_key=idem,
                                input_reference=body.get("input_reference")
                                if isinstance(body.get("input_reference"), dict)
                                else {},
                            )
                            if job is None:
                                self._send(200, {"deduplicated": True, "idempotency_key": idem})
                            else:
                                self._send(201, job.to_dict())
                            return
                    if len(parts) == 4 and parts[:2] == ["v1", "automation-jobs"] and parts[3] == "cancel":
                        job = store.get_job(parts[2])
                        if job is None or job.tenant_id != tenant:
                            self._send(404, {"error": "JOB_NOT_FOUND"})
                            return
                        ok = store.cancel_job(parts[2])
                        self._send(200, {"job_id": parts[2], "cancelled": ok})
                        return
                    self._send(404, {"error": "NOT_FOUND"})
                except AutomationSecurityError as exc:
                    self._send(403, {"error": "FORBIDDEN", "message": str(exc)})
                except Exception as exc:
                    self._send(400, {"error": "BAD_REQUEST", "message": str(exc)})

        self._httpd = ThreadingHTTPServer((host, port), Handler)
        self.host = host
        self.port = int(self._httpd.server_address[1])
        self.base_url = f"http://{self.host}:{self.port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def start(self) -> "RunningAutomationAPI":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()

    def __enter__(self) -> "RunningAutomationAPI":
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()
