"""Independent Simulated Business Providers with Separate SQLite Transaction Boundaries.

Each provider (Inventory, Fulfillment, Payment, Order) owns its own SQLite database file,
ensuring no single local DB transaction can roll back across services — genuinely exercising
distributed Saga orchestration, forward recovery, and backward compensation.
"""

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from .models import (
    FulfillmentStatus,
    InventoryReservationStatus,
    ProviderCapability,
    redact_address,
)


class ProviderConflictError(RuntimeError):
    """Raised on CAS version mismatch or invalid business state transition (e.g., already shipped)."""


class ProviderTimeoutUnknownError(TimeoutError):
    """Raised when an external provider committed or may have committed, but response was lost."""


def _open_db(path: Path | str) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10.0, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    # WAL + synchronous=NORMAL is process-crash-safe while removing redundant per-commit fsync stalls (P6.3 OPT-01)
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.execute("PRAGMA cache_size=-16000")
    return conn


_CONN_LOCKS: dict[int, threading.RLock] = {}
_CONN_LOCKS_GUARD = threading.Lock()


def _conn_lock(conn: sqlite3.Connection) -> threading.RLock:
    cid = id(conn)
    with _CONN_LOCKS_GUARD:
        lock = _CONN_LOCKS.get(cid)
        if lock is None:
            lock = threading.RLock()
            _CONN_LOCKS[cid] = lock
        return lock


@contextmanager
def _tx(conn: sqlite3.Connection) -> Iterator[None]:
    with _conn_lock(conn):
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield
            conn.commit()
        except BaseException:
            conn.rollback()
            raise


# ---------------------------------------------------------------------------
# 1. Independent Inventory Service
# ---------------------------------------------------------------------------


class InventoryService:
    """Independent Inventory DB enforcing non-negative stock, atomic reservation, and idempotency."""

    capability = ProviderCapability(provider_id="inventory-service")

    def __init__(self, db_path: Path | str) -> None:
        self.db = _open_db(db_path)
        with _tx(self.db):
            self.db.executescript(
                """
                CREATE TABLE IF NOT EXISTS inventory_items (
                    tenant_id TEXT NOT NULL,
                    sku_id TEXT NOT NULL,
                    warehouse_id TEXT NOT NULL,
                    total_stock INTEGER NOT NULL CHECK(total_stock >= 0),
                    available_stock INTEGER NOT NULL CHECK(available_stock >= 0),
                    reserved_stock INTEGER NOT NULL CHECK(reserved_stock >= 0),
                    allocated_stock INTEGER NOT NULL CHECK(allocated_stock >= 0),
                    version INTEGER NOT NULL,
                    PRIMARY KEY (tenant_id, sku_id, warehouse_id)
                );
                CREATE TABLE IF NOT EXISTS inventory_reservations (
                    reservation_id TEXT PRIMARY KEY,
                    business_operation_id TEXT NOT NULL UNIQUE,
                    tenant_id TEXT NOT NULL,
                    sku_id TEXT NOT NULL,
                    warehouse_id TEXT NOT NULL,
                    quantity INTEGER NOT NULL CHECK(quantity > 0),
                    reservation_status TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    version INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_inventory_resv_tenant_sku
                    ON inventory_reservations(tenant_id, sku_id, reservation_status);
                """
            )

    def close(self) -> None:
        self.db.close()

    def seed_stock(
        self, *, tenant_id: str, sku_id: str, warehouse_id: str = "WH-SH-01", total_stock: int = 10
    ) -> None:
        with _tx(self.db):
            self.db.execute(
                """INSERT INTO inventory_items (
                    tenant_id, sku_id, warehouse_id, total_stock, available_stock,
                    reserved_stock, allocated_stock, version
                ) VALUES (?, ?, ?, ?, ?, 0, 0, 1)
                ON CONFLICT(tenant_id, sku_id, warehouse_id) DO UPDATE SET
                    total_stock=excluded.total_stock, available_stock=excluded.available_stock,
                    reserved_stock=0, allocated_stock=0, version=version+1""",
                (tenant_id, sku_id, warehouse_id, total_stock, total_stock),
            )

    def query_stock(
        self, *, tenant_id: str, sku_id: str, warehouse_id: str = "WH-SH-01"
    ) -> dict[str, Any] | None:
        row = self.db.execute(
            "SELECT * FROM inventory_items WHERE tenant_id=? AND sku_id=? AND warehouse_id=?",
            (tenant_id, sku_id, warehouse_id),
        ).fetchone()
        return dict(row) if row is not None else None

    def query_reservation(self, business_operation_id: str) -> dict[str, Any] | None:
        row = self.db.execute(
            "SELECT * FROM inventory_reservations WHERE business_operation_id=?",
            (business_operation_id,),
        ).fetchone()
        return dict(row) if row is not None else None

    def reserve(
        self,
        *,
        business_operation_id: str,
        tenant_id: str,
        sku_id: str,
        quantity: int,
        warehouse_id: str = "WH-SH-01",
        ttl_seconds: int = 900,
    ) -> dict[str, Any]:
        if quantity <= 0:
            raise ValueError("Reservation quantity must be positive")
        expires = (datetime.now(UTC) + timedelta(seconds=ttl_seconds)).isoformat()
        with _tx(self.db):
            existing = self.db.execute(
                "SELECT * FROM inventory_reservations WHERE business_operation_id=?",
                (business_operation_id,),
            ).fetchone()
            if existing is not None:
                return dict(existing)

            item = self.db.execute(
                "SELECT * FROM inventory_items WHERE tenant_id=? AND sku_id=? AND warehouse_id=?",
                (tenant_id, sku_id, warehouse_id),
            ).fetchone()
            if item is None or int(item["available_stock"]) < quantity:
                raise ProviderConflictError(f"INSUFFICIENT_STOCK for {sku_id}")

            cur = self.db.execute(
                """UPDATE inventory_items
                SET available_stock = available_stock - ?,
                    reserved_stock = reserved_stock + ?,
                    version = version + 1
                WHERE tenant_id=? AND sku_id=? AND warehouse_id=? AND version=? AND available_stock >= ?""",
                (quantity, quantity, tenant_id, sku_id, warehouse_id, int(item["version"]), quantity),
            )
            if cur.rowcount == 0:
                raise ProviderConflictError("INVENTORY_CAS_CONFLICT")

            res_id = "invres-" + uuid4().hex[:10]
            self.db.execute(
                """INSERT INTO inventory_reservations (
                    reservation_id, business_operation_id, tenant_id, sku_id, warehouse_id,
                    quantity, reservation_status, expires_at, version
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)""",
                (
                    res_id, business_operation_id, tenant_id, sku_id, warehouse_id,
                    quantity, InventoryReservationStatus.RESERVED.value, expires,
                ),
            )
            row = self.db.execute(
                "SELECT * FROM inventory_reservations WHERE reservation_id=?", (res_id,)
            ).fetchone()
            return dict(row)

    def allocate(self, reservation_id: str) -> dict[str, Any]:
        with _tx(self.db):
            res = self.db.execute(
                "SELECT * FROM inventory_reservations WHERE reservation_id=?", (reservation_id,)
            ).fetchone()
            if res is None:
                raise KeyError(f"Unknown reservation: {reservation_id}")
            if res["reservation_status"] == InventoryReservationStatus.ALLOCATED.value:
                return dict(res)  # Idempotent!
            if res["reservation_status"] != InventoryReservationStatus.RESERVED.value:
                raise ProviderConflictError(
                    f"Cannot allocate reservation in status {res['reservation_status']}"
                )
            qty = int(res["quantity"])
            self.db.execute(
                """UPDATE inventory_items
                SET reserved_stock = reserved_stock - ?,
                    allocated_stock = allocated_stock + ?,
                    version = version + 1
                WHERE tenant_id=? AND sku_id=? AND warehouse_id=?""",
                (qty, qty, res["tenant_id"], res["sku_id"], res["warehouse_id"]),
            )
            self.db.execute(
                "UPDATE inventory_reservations SET reservation_status=?, version=version+1 WHERE reservation_id=?",
                (InventoryReservationStatus.ALLOCATED.value, reservation_id),
            )
            row = self.db.execute(
                "SELECT * FROM inventory_reservations WHERE reservation_id=?", (reservation_id,)
            ).fetchone()
            return dict(row)

    def release(self, reservation_id: str, *, uncertain_fulfillment: bool = False) -> dict[str, Any]:
        with _tx(self.db):
            res = self.db.execute(
                "SELECT * FROM inventory_reservations WHERE reservation_id=?", (reservation_id,)
            ).fetchone()
            if res is None:
                raise KeyError(f"Unknown reservation: {reservation_id}")
            if res["reservation_status"] == InventoryReservationStatus.RELEASED.value:
                return dict(res)  # Idempotent!
            if res["reservation_status"] == InventoryReservationStatus.ALLOCATED.value:
                raise ProviderConflictError(
                    "Cannot directly release ALLOCATED inventory as ordinary reservation"
                )
            if uncertain_fulfillment:
                self.db.execute(
                    "UPDATE inventory_reservations SET reservation_status=?, version=version+1 WHERE reservation_id=?",
                    (InventoryReservationStatus.RECONCILIATION_REQUIRED.value, reservation_id),
                )
                row = self.db.execute(
                    "SELECT * FROM inventory_reservations WHERE reservation_id=?", (reservation_id,)
                ).fetchone()
                return dict(row)
            qty = int(res["quantity"])
            self.db.execute(
                """UPDATE inventory_items
                SET reserved_stock = reserved_stock - ?,
                    available_stock = available_stock + ?,
                    version = version + 1
                WHERE tenant_id=? AND sku_id=? AND warehouse_id=?""",
                (qty, qty, res["tenant_id"], res["sku_id"], res["warehouse_id"]),
            )
            self.db.execute(
                "UPDATE inventory_reservations SET reservation_status=?, version=version+1 WHERE reservation_id=?",
                (InventoryReservationStatus.RELEASED.value, reservation_id),
            )
            row = self.db.execute(
                "SELECT * FROM inventory_reservations WHERE reservation_id=?", (reservation_id,)
            ).fetchone()
            return dict(row)


# ---------------------------------------------------------------------------
# 2. Independent Fulfillment Service
# ---------------------------------------------------------------------------


class FulfillmentService:
    """Independent Fulfillment DB with atomic CAS for ship-vs-cancel & concurrent address updates."""

    capability = ProviderCapability(provider_id="fulfillment-service")

    def __init__(self, db_path: Path | str) -> None:
        self.db = _open_db(db_path)
        self.inject_timeout_after_commit: bool = False
        self.inject_reject_create: bool = False
        with _tx(self.db):
            self.db.executescript(
                """
                CREATE TABLE IF NOT EXISTS fulfillment_orders (
                    fulfillment_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    order_id TEXT NOT NULL,
                    exchange_id TEXT NOT NULL,
                    inventory_reservation_id TEXT NOT NULL,
                    fulfillment_status TEXT NOT NULL,
                    shipping_address_ref TEXT NOT NULL,
                    merchant_reference TEXT NOT NULL UNIQUE,
                    version INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_fulfillment_orders_order
                    ON fulfillment_orders(order_id);
                """
            )

    def close(self) -> None:
        self.db.close()

    def create_fulfillment(
        self,
        *,
        tenant_id: str,
        order_id: str,
        merchant_reference: str,
        shipping_address_ref: str,
        exchange_id: str = "",
        inventory_reservation_id: str = "",
        initial_status: FulfillmentStatus = FulfillmentStatus.CREATED,
    ) -> dict[str, Any]:
        if self.inject_reject_create:
            raise ProviderConflictError("FULFILLMENT_PROVIDER_REJECTED")
        with _tx(self.db):
            existing = self.db.execute(
                "SELECT * FROM fulfillment_orders WHERE merchant_reference=?",
                (merchant_reference,),
            ).fetchone()
            if existing is not None:
                return dict(existing)
            fid = "ful-" + uuid4().hex[:10]
            self.db.execute(
                """INSERT INTO fulfillment_orders (
                    fulfillment_id, tenant_id, order_id, exchange_id, inventory_reservation_id,
                    fulfillment_status, shipping_address_ref, merchant_reference, version
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)""",
                (
                    fid, tenant_id, order_id, exchange_id, inventory_reservation_id,
                    initial_status.value, shipping_address_ref, merchant_reference,
                ),
            )
            row = self.db.execute(
                "SELECT * FROM fulfillment_orders WHERE fulfillment_id=?", (fid,)
            ).fetchone()
            result = dict(row)
        # Fault injection: committed externally, but network response lost -> UNKNOWN!
        if self.inject_timeout_after_commit:
            self.inject_timeout_after_commit = False
            raise ProviderTimeoutUnknownError(
                f"Fulfillment create timed out after external commit for {merchant_reference}"
            )
        return result

    def query_by_merchant_ref(self, merchant_reference: str) -> dict[str, Any] | None:
        row = self.db.execute(
            "SELECT * FROM fulfillment_orders WHERE merchant_reference=?", (merchant_reference,)
        ).fetchone()
        return dict(row) if row is not None else None

    def get_fulfillment(self, fulfillment_id: str) -> dict[str, Any] | None:
        row = self.db.execute(
            "SELECT * FROM fulfillment_orders WHERE fulfillment_id=?", (fulfillment_id,)
        ).fetchone()
        return dict(row) if row is not None else None

    def list_for_order(self, order_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT * FROM fulfillment_orders WHERE order_id=?", (order_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    def transition_status(
        self, fulfillment_id: str, new_status: FulfillmentStatus, *, expected_version: int
    ) -> dict[str, Any]:
        with _tx(self.db):
            cur = self.db.execute(
                """UPDATE fulfillment_orders
                SET fulfillment_status=?, version=version+1
                WHERE fulfillment_id=? AND version=?""",
                (new_status.value, fulfillment_id, expected_version),
            )
            if cur.rowcount == 0:
                raise ProviderConflictError("FULFILLMENT_CAS_VERSION_MISMATCH")
            row = self.db.execute(
                "SELECT * FROM fulfillment_orders WHERE fulfillment_id=?", (fulfillment_id,)
            ).fetchone()
            return dict(row)

    def cancel_fulfillment(self, fulfillment_id: str, *, expected_version: int) -> dict[str, Any]:
        with _tx(self.db):
            row = self.db.execute(
                "SELECT * FROM fulfillment_orders WHERE fulfillment_id=?", (fulfillment_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Unknown fulfillment: {fulfillment_id}")
            if row["fulfillment_status"] == FulfillmentStatus.CANCELLED.value:
                return dict(row)
            if row["fulfillment_status"] not in self.capability.cancellable_statuses:
                raise ProviderConflictError(
                    f"FULFILLMENT_NOT_CANCELLABLE in status {row['fulfillment_status']}"
                )
            cur = self.db.execute(
                """UPDATE fulfillment_orders
                SET fulfillment_status=?, version=version+1
                WHERE fulfillment_id=? AND version=?""",
                (FulfillmentStatus.CANCELLED.value, fulfillment_id, expected_version),
            )
            if cur.rowcount == 0:
                raise ProviderConflictError("FULFILLMENT_CANCEL_CAS_CONFLICT")
            updated = self.db.execute(
                "SELECT * FROM fulfillment_orders WHERE fulfillment_id=?", (fulfillment_id,)
            ).fetchone()
            return dict(updated)

    def update_address(
        self, fulfillment_id: str, *, new_address_ref: str, expected_version: int
    ) -> dict[str, Any]:
        if len(new_address_ref.strip()) < 6:
            raise ValueError("Invalid shipping address format")
        with _tx(self.db):
            row = self.db.execute(
                "SELECT * FROM fulfillment_orders WHERE fulfillment_id=?", (fulfillment_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Unknown fulfillment: {fulfillment_id}")
            if row["fulfillment_status"] not in self.capability.address_updatable_statuses:
                raise ProviderConflictError(
                    f"ADDRESS_UPDATE_NOT_ALLOWED in status {row['fulfillment_status']}"
                )
            cur = self.db.execute(
                """UPDATE fulfillment_orders
                SET shipping_address_ref=?, version=version+1
                WHERE fulfillment_id=? AND version=?""",
                (new_address_ref, fulfillment_id, expected_version),
            )
            if cur.rowcount == 0:
                raise ProviderConflictError("ADDRESS_UPDATE_CAS_CONFLICT")
            updated = self.db.execute(
                "SELECT * FROM fulfillment_orders WHERE fulfillment_id=?", (fulfillment_id,)
            ).fetchone()
            return dict(updated)


# ---------------------------------------------------------------------------
# 3. Independent Payment Sandbox Service
# ---------------------------------------------------------------------------


class PaymentLedgerService:
    """Independent Payment DB enforcing idempotency_key uniqueness and paid-amount ceilings."""

    capability = ProviderCapability(provider_id="payment-sandbox")

    def __init__(self, db_path: Path | str) -> None:
        self.db = _open_db(db_path)
        self.inject_response_lost: bool = False
        with _tx(self.db):
            self.db.executescript(
                """
                CREATE TABLE IF NOT EXISTS order_payments (
                    order_id TEXT PRIMARY KEY,
                    paid_minor INTEGER NOT NULL,
                    currency TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS payment_refunds (
                    external_ref TEXT PRIMARY KEY,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    order_id TEXT NOT NULL,
                    amount_minor INTEGER NOT NULL,
                    currency TEXT NOT NULL,
                    status TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_payment_refunds_order
                    ON payment_refunds(order_id);
                """
            )

    def close(self) -> None:
        self.db.close()

    def seed_payment(self, *, order_id: str, paid_minor: int, currency: str = "CNY") -> None:
        with _tx(self.db):
            self.db.execute(
                """INSERT INTO order_payments (order_id, paid_minor, currency)
                VALUES (?, ?, ?)
                ON CONFLICT(order_id) DO UPDATE SET paid_minor=excluded.paid_minor""",
                (order_id, paid_minor, currency),
            )

    def refund(
        self, *, idempotency_key: str, order_id: str, amount_minor: int, currency: str = "CNY"
    ) -> dict[str, Any]:
        with _tx(self.db):
            existing = self.db.execute(
                "SELECT * FROM payment_refunds WHERE idempotency_key=?", (idempotency_key,)
            ).fetchone()
            if existing is not None:
                return dict(existing)
            pay = self.db.execute(
                "SELECT paid_minor FROM order_payments WHERE order_id=?", (order_id,)
            ).fetchone()
            if pay is None:
                raise ProviderConflictError(f"ORDER_PAYMENT_NOT_FOUND: {order_id}")
            already = int(
                self.db.execute(
                    "SELECT COALESCE(SUM(amount_minor), 0) FROM payment_refunds WHERE order_id=?",
                    (order_id,),
                ).fetchone()[0]
            )
            if already + amount_minor > int(pay["paid_minor"]):
                raise ProviderConflictError("OVER_REFUND_BLOCKED")
            ext_ref = "payref-" + uuid4().hex[:10]
            self.db.execute(
                """INSERT INTO payment_refunds (
                    external_ref, idempotency_key, order_id, amount_minor, currency, status
                ) VALUES (?, ?, ?, ?, ?, 'CONFIRMED')""",
                (ext_ref, idempotency_key, order_id, amount_minor, currency),
            )
            row = self.db.execute(
                "SELECT * FROM payment_refunds WHERE external_ref=?", (ext_ref,)
            ).fetchone()
            res = dict(row)
        if self.inject_response_lost:
            self.inject_response_lost = False
            raise ProviderTimeoutUnknownError(f"Payment response lost for {idempotency_key}")
        return res

    def query_by_idempotency_key(self, idempotency_key: str) -> dict[str, Any] | None:
        row = self.db.execute(
            "SELECT * FROM payment_refunds WHERE idempotency_key=?", (idempotency_key,)
        ).fetchone()
        return dict(row) if row is not None else None

    def list_refunds(self, *, order_id: str | None = None) -> list[dict[str, Any]]:
        if order_id:
            rows = self.db.execute(
                "SELECT * FROM payment_refunds WHERE order_id=?", (order_id,)
            ).fetchall()
        else:
            rows = self.db.execute("SELECT * FROM payment_refunds").fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# 4. Commerce Local Order Service
# ---------------------------------------------------------------------------


class OrderService:
    """Authoritative Commerce Order & Exchange local state store."""

    def __init__(self, db_path: Path | str) -> None:
        self.db = _open_db(db_path)
        self.inject_local_finalize_error: bool = False
        with _tx(self.db):
            self.db.executescript(
                """
                CREATE TABLE IF NOT EXISTS commerce_orders (
                    order_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    paid_minor INTEGER NOT NULL,
                    refunded_minor INTEGER NOT NULL,
                    currency TEXT NOT NULL,
                    shipping_address_ref TEXT NOT NULL,
                    version INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS commerce_exchanges (
                    exchange_id TEXT PRIMARY KEY,
                    order_id TEXT NOT NULL,
                    target_sku_id TEXT NOT NULL,
                    fulfillment_id TEXT NOT NULL,
                    status TEXT NOT NULL
                );
                """
            )

    def close(self) -> None:
        self.db.close()

    def seed_order(
        self,
        *,
        order_id: str,
        tenant_id: str,
        status: str = "PAID",
        paid_minor: int = 69900,
        currency: str = "CNY",
        shipping_address_ref: str = "Shanghai Pudong No.100",
    ) -> None:
        with _tx(self.db):
            self.db.execute(
                """INSERT INTO commerce_orders (
                    order_id, tenant_id, status, paid_minor, refunded_minor, currency,
                    shipping_address_ref, version
                ) VALUES (?, ?, ?, ?, 0, ?, ?, 1)
                ON CONFLICT(order_id) DO UPDATE SET
                    status=excluded.status, paid_minor=excluded.paid_minor,
                    shipping_address_ref=excluded.shipping_address_ref, version=version+1""",
                (order_id, tenant_id, status, paid_minor, currency, shipping_address_ref),
            )

    def get_order(self, order_id: str, *, mask_pii: bool = False) -> dict[str, Any] | None:
        row = self.db.execute(
            "SELECT * FROM commerce_orders WHERE order_id=?", (order_id,)
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        if mask_pii:
            d["shipping_address_ref"] = redact_address(str(d["shipping_address_ref"]))
        return d

    def finalize_cancel(self, order_id: str, *, refunded_minor: int) -> dict[str, Any]:
        if self.inject_local_finalize_error:
            self.inject_local_finalize_error = False
            raise RuntimeError("LOCAL_ORDER_FINALIZE_TRANSIENT_FAILURE")
        with _tx(self.db):
            self.db.execute(
                """UPDATE commerce_orders
                SET status='CANCELLED', refunded_minor=MAX(refunded_minor, ?), version=version+1
                WHERE order_id=?""",
                (refunded_minor, order_id),
            )
            row = self.db.execute(
                "SELECT * FROM commerce_orders WHERE order_id=?", (order_id,)
            ).fetchone()
            return dict(row)

    def finalize_exchange(
        self, *, exchange_id: str, order_id: str, target_sku_id: str, fulfillment_id: str
    ) -> dict[str, Any]:
        if self.inject_local_finalize_error:
            self.inject_local_finalize_error = False
            raise RuntimeError("LOCAL_EXCHANGE_FINALIZE_TRANSIENT_FAILURE")
        with _tx(self.db):
            self.db.execute(
                """INSERT INTO commerce_exchanges (
                    exchange_id, order_id, target_sku_id, fulfillment_id, status
                ) VALUES (?, ?, ?, ?, 'COMPLETED')
                ON CONFLICT(exchange_id) DO UPDATE SET status='COMPLETED'""",
                (exchange_id, order_id, target_sku_id, fulfillment_id),
            )
            self.db.execute(
                "UPDATE commerce_orders SET status='EXCHANGED', version=version+1 WHERE order_id=?",
                (order_id,),
            )
            return {
                "exchange_id": exchange_id,
                "order_id": order_id,
                "target_sku_id": target_sku_id,
                "fulfillment_id": fulfillment_id,
                "status": "COMPLETED",
            }

    def sync_address(self, order_id: str, *, new_address_ref: str) -> dict[str, Any]:
        if self.inject_local_finalize_error:
            self.inject_local_finalize_error = False
            raise RuntimeError("LOCAL_ADDRESS_SYNC_TRANSIENT_FAILURE")
        with _tx(self.db):
            self.db.execute(
                "UPDATE commerce_orders SET shipping_address_ref=?, version=version+1 WHERE order_id=?",
                (new_address_ref, order_id),
            )
            row = self.db.execute(
                "SELECT * FROM commerce_orders WHERE order_id=?", (order_id,)
            ).fetchone()
            return dict(row)
