"""Commerce Platform v1.0 HTTP REST API for P5.3 Web Console & Automation Integration."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

from .saga import SagaCoordinator, SagaSecurityError
from .services import FulfillmentService, InventoryService, OrderService


class RunningCommercePlatformAPI:
    """Tenant-isolated Commerce Platform REST server with PII-redacted address views."""

    def __init__(
        self,
        *,
        coordinator: SagaCoordinator,
        inventory: InventoryService,
        fulfillment: FulfillmentService,
        orders: OrderService,
        host: str = "127.0.0.1",
        port: int = 0,
    ) -> None:
        self.coordinator = coordinator
        self.inventory = inventory
        self.fulfillment = fulfillment
        self.orders = orders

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

            def _tenant(self) -> str | None:
                t = (self.headers.get("X-Nexus-Tenant") or "").strip()
                if not t:
                    self._send(401, {"error": "AUTHENTICATION_REQUIRED"})
                    return None
                return t

            def _read_json(self) -> dict[str, Any]:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0:
                    return {}
                val = json.loads(self.rfile.read(length).decode("utf8"))
                return val if isinstance(val, dict) else {}

            def do_GET(self) -> None:
                tenant = self._tenant()
                if tenant is None:
                    return
                parts = [p for p in urlsplit(self.path).path.split("/") if p]
                if parts == ["v1", "commerce", "sagas"]:
                    sagas = [s.to_dict() for s in coordinator.store.list_sagas(tenant_id=tenant)]
                    self._send(200, {"items": sagas, "count": len(sagas)})
                    return
                if len(parts) == 4 and parts[:3] == ["v1", "commerce", "sagas"]:
                    saga = coordinator.store.get_saga(parts[3])
                    if saga is None or saga.tenant_id != tenant:
                        self._send(404, {"error": "SAGA_NOT_FOUND"})
                        return
                    self._send(200, saga.to_dict())
                    return
                if len(parts) == 5 and parts[:3] == ["v1", "commerce", "sagas"] and parts[4] == "steps":
                    saga = coordinator.store.get_saga(parts[3])
                    if saga is None or saga.tenant_id != tenant:
                        self._send(404, {"error": "SAGA_NOT_FOUND"})
                        return
                    self._send(200, {"saga_id": saga.saga_id, "steps": [s.to_dict() for s in saga.steps]})
                    return
                if len(parts) == 5 and parts[:3] == ["v1", "commerce", "sagas"] and parts[4] == "compensations":
                    saga = coordinator.store.get_saga(parts[3])
                    if saga is None or saga.tenant_id != tenant:
                        self._send(404, {"error": "SAGA_NOT_FOUND"})
                        return
                    comps = [
                        s.to_dict()
                        for s in saga.steps
                        if s.compensation_reference or s.step_status.value in {"COMPENSATING", "COMPENSATED"}
                    ]
                    self._send(200, {"saga_id": saga.saga_id, "compensations": comps})
                    return
                if len(parts) == 4 and parts[:3] == ["v1", "commerce", "fulfillments"]:
                    ful = fulfillment.get_fulfillment(parts[3])
                    if ful is None or ful["tenant_id"] != tenant:
                        self._send(404, {"error": "FULFILLMENT_NOT_FOUND"})
                        return
                    self._send(200, ful)
                    return
                if len(parts) == 4 and parts[:3] == ["v1", "commerce", "inventory"]:
                    stock = inventory.query_stock(tenant_id=tenant, sku_id=parts[3])
                    if stock is None:
                        self._send(404, {"error": "SKU_NOT_FOUND"})
                        return
                    self._send(200, stock)
                    return
                if len(parts) == 4 and parts[:3] == ["v1", "commerce", "orders"]:
                    order = orders.get_order(parts[3], mask_pii=True)
                    if order is None or order["tenant_id"] != tenant:
                        self._send(404, {"error": "ORDER_NOT_FOUND"})
                        return
                    self._send(200, order)
                    return
                self._send(404, {"error": "NOT_FOUND"})

            def do_POST(self) -> None:
                tenant = self._tenant()
                if tenant is None:
                    return
                parts = [p for p in urlsplit(self.path).path.split("/") if p]
                body = self._read_json()
                try:
                    if len(parts) == 5 and parts[:3] == ["v1", "commerce", "proposals"] and parts[4] == "approve":
                        prop = coordinator.store.get_proposal(parts[3])
                        if prop is None or prop.tenant_id != tenant:
                            self._send(404, {"error": "PROPOSAL_NOT_FOUND"})
                            return
                        approved = coordinator.authorize_proposal(
                            parts[3], approval_reference=str(body.get("approval_reference", "APR-API"))
                        )
                        self._send(200, approved.to_dict())
                        return
                    if len(parts) == 5 and parts[:3] == ["v1", "commerce", "sagas"]:
                        sid, action = parts[3], parts[4]
                        saga = coordinator.store.get_saga(sid)
                        if saga is None or saga.tenant_id != tenant:
                            self._send(404, {"error": "SAGA_NOT_FOUND"})
                            return
                        if action == "execute":
                            done = coordinator.execute_saga(sid, owner_id=str(body.get("owner_id", "api-worker")))
                            self._send(200, done.to_dict())
                            return
                        if action == "reconcile":
                            done = coordinator.reconcile_and_resume(sid, owner_id="api-reconciler")
                            self._send(200, done.to_dict())
                            return
                    self._send(404, {"error": "NOT_FOUND"})
                except SagaSecurityError as exc:
                    self._send(403, {"error": "FORBIDDEN", "message": str(exc)})
                except Exception as exc:
                    self._send(400, {"error": "BAD_REQUEST", "message": str(exc)})

        self._httpd = ThreadingHTTPServer((host, port), Handler)
        self.host = host
        self.port = int(self._httpd.server_address[1])
        self.base_url = f"http://{self.host}:{self.port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def start(self) -> "RunningCommercePlatformAPI":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()

    def __enter__(self) -> "RunningCommercePlatformAPI":
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()
