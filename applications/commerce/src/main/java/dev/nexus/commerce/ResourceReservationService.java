package dev.nexus.commerce;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.UUID;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

/**
 * Manages refundable balance reservations to prevent double-counting or over-refunding
 * while effects are PREPARED, EXECUTING, UNKNOWN, or awaiting local finalization.
 */
@Service
@ConditionalOnProperty(name = "nexus.mode", havingValue = "commerce", matchIfMissing = true)
class ResourceReservationService {
    private final JdbcTemplate db;

    ResourceReservationService(JdbcTemplate db) {
        this.db = db;
    }

    private static long num(Map<String, Object> row, String key) {
        return ((Number) row.get(key)).longValue();
    }

    private static String str(Map<String, Object> row, String key) {
        return Objects.toString(row.get(key));
    }

    /**
     * Reserve refundable amount for an effect inside Transaction A.
     * Assumes the order row is already locked FOR UPDATE.
     */
    String reserve(
        String tenant,
        String effectId,
        String intentId,
        String orderId,
        String itemId,
        long amountMinor,
        String currency,
        int quantity
    ) {
        var existing = db.queryForList(
            "SELECT reservation_id, status, amount_minor FROM resource_reservations WHERE tenant=? AND effect_id=?",
            tenant, effectId
        );
        if (!existing.isEmpty()) {
            return str(existing.getFirst(), "reservation_id");
        }
        var items = db.queryForList(
            "SELECT paid_minor, refundable_minor, refunded_minor, reserved_minor FROM order_items WHERE tenant=? AND order_id=? AND id=? FOR UPDATE",
            tenant, orderId, itemId
        );
        if (items.isEmpty()) {
            throw ApiError.missing("ITEM_NOT_FOUND");
        }
        var item = items.getFirst();
        long itemAvailable = num(item, "refundable_minor") - num(item, "refunded_minor") - num(item, "reserved_minor");
        if (amountMinor <= 0 || amountMinor > itemAvailable) {
            throw ApiError.bad("REFUND_LIMIT_EXCEEDED");
        }
        var orders = db.queryForList(
            "SELECT total_minor FROM orders WHERE tenant=? AND id=?",
            tenant, orderId
        );
        if (orders.isEmpty()) {
            throw ApiError.missing("ORDER_NOT_FOUND");
        }
        long orderTotal = num(orders.getFirst(), "total_minor");
        Long used = db.queryForObject(
            "SELECT COALESCE(SUM(refunded_minor + reserved_minor), 0)::bigint FROM order_items WHERE tenant=? AND order_id=?",
            Long.class, tenant, orderId
        );
        if (amountMinor > orderTotal - Objects.requireNonNull(used)) {
            throw ApiError.bad("REFUND_LIMIT_EXCEEDED");
        }
        if (db.update("""
            UPDATE order_items
            SET reserved_minor = reserved_minor + ?,
                reserved_quantity = reserved_quantity + ?
            WHERE tenant=? AND order_id=? AND id=?
              AND refundable_minor - refunded_minor - reserved_minor >= ?
              AND quantity - refunded_quantity - reserved_quantity >= ?
            """, amountMinor, quantity, tenant, orderId, itemId, amountMinor, quantity) != 1) {
            throw ApiError.bad("REFUND_LIMIT_EXCEEDED");
        }
        String reservationId = "res-" + UUID.randomUUID();
        String resourceKey = "order:" + orderId + "/item:" + itemId;
        db.update("""
            INSERT INTO resource_reservations(
                tenant, reservation_id, effect_id, intent_id, order_id, item_id, resource_key,
                amount_minor, currency, quantity, status, version
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'RESERVED', 1)
            """, tenant, reservationId, effectId, intentId, orderId, itemId, resourceKey, amountMinor, currency, quantity);
        return reservationId;
    }

    /**
     * Atomically consume reservation into confirmed refunded_minor inside Transaction D.
     * Idempotent: if already CONSUMED, does not increment refunded_minor again.
     * Returns true if consumption was performed in this call, false if already consumed.
     */
    boolean consume(String tenant, String effectId) {
        var rows = db.queryForList(
            "SELECT * FROM resource_reservations WHERE tenant=? AND effect_id=? FOR UPDATE",
            tenant, effectId
        );
        if (rows.isEmpty()) {
            throw ApiError.conflict("RESERVATION_NOT_FOUND");
        }
        var res = rows.getFirst();
        String status = str(res, "status");
        if ("CONSUMED".equals(status)) {
            return false;
        }
        if (!"RESERVED".equals(status) && !"HELD_FOR_RECONCILIATION".equals(status)) {
            throw ApiError.conflict("ILLEGAL_RESERVATION_TRANSITION");
        }
        long amount = num(res, "amount_minor");
        int qty = (int) num(res, "quantity");
        String orderId = str(res, "order_id");
        String itemId = str(res, "item_id");
        if (db.update("""
            UPDATE order_items
            SET reserved_minor = reserved_minor - ?,
                refunded_minor = refunded_minor + ?,
                reserved_quantity = reserved_quantity - ?,
                refunded_quantity = refunded_quantity + ?
            WHERE tenant=? AND order_id=? AND id=?
              AND reserved_minor >= ?
              AND refunded_minor + ? <= refundable_minor
              AND reserved_quantity >= ?
              AND refunded_quantity + ? <= quantity
            """, amount, amount, qty, qty, tenant, orderId, itemId, amount, amount, qty, qty) != 1) {
            throw ApiError.bad("REFUND_LIMIT_EXCEEDED");
        }
        if (db.update("""
            UPDATE resource_reservations
            SET status='CONSUMED', version=version+1, updated_at=now()
            WHERE tenant=? AND effect_id=? AND status IN ('RESERVED', 'HELD_FOR_RECONCILIATION')
            """, tenant, effectId) != 1) {
            throw ApiError.conflict("ILLEGAL_RESERVATION_TRANSITION");
        }
        return true;
    }

    /**
     * Keep reservation locked for UNKNOWN / RECONCILIATION_REQUIRED outcomes.
     * Never releases reserved_minor while external effect is uncertain.
     */
    void holdForReconciliation(String tenant, String effectId) {
        db.update("""
            UPDATE resource_reservations
            SET status='HELD_FOR_RECONCILIATION', version=version+1, updated_at=now()
            WHERE tenant=? AND effect_id=? AND status='RESERVED'
            """, tenant, effectId);
    }

    /**
     * Release reservation ONLY when there is trusted evidence of NO_EFFECT_CONFIRMED.
     */
    void release(String tenant, String effectId) {
        var rows = db.queryForList(
            "SELECT * FROM resource_reservations WHERE tenant=? AND effect_id=? FOR UPDATE",
            tenant, effectId
        );
        if (rows.isEmpty()) return;
        var res = rows.getFirst();
        if ("RELEASED".equals(res.get("status"))) return;
        if (!"RESERVED".equals(res.get("status"))) {
            throw ApiError.conflict("ILLEGAL_RESERVATION_TRANSITION");
        }
        long amount = num(res, "amount_minor");
        int qty = (int) num(res, "quantity");
        String orderId = str(res, "order_id");
        String itemId = str(res, "item_id");
        if (db.update("""
            UPDATE order_items
            SET reserved_minor = reserved_minor - ?,
                reserved_quantity = reserved_quantity - ?
            WHERE tenant=? AND order_id=? AND id=?
              AND reserved_minor >= ?
              AND reserved_quantity >= ?
            """, amount, qty, tenant, orderId, itemId, amount, qty) != 1) {
            throw ApiError.conflict("RESERVATION_UNDERFLOW");
        }
        db.update("""
            UPDATE resource_reservations
            SET status='RELEASED', version=version+1, updated_at=now()
            WHERE tenant=? AND effect_id=? AND status='RESERVED'
            """, tenant, effectId);
    }

    Map<String, Object> findByEffect(String tenant, String effectId) {
        var rows = db.queryForList(
            "SELECT * FROM resource_reservations WHERE tenant=? AND effect_id=?",
            tenant, effectId
        );
        return rows.isEmpty() ? null : rows.getFirst();
    }

    Map<String, Object> orderBalance(String tenant, String orderId) {
        var orders = db.queryForList(
            "SELECT total_minor, currency FROM orders WHERE tenant=? AND id=?",
            tenant, orderId
        );
        if (orders.isEmpty()) throw ApiError.missing("ORDER_NOT_FOUND");
        var order = orders.getFirst();
        var items = db.queryForList("""
            SELECT id, product_id, paid_minor, refundable_minor, refunded_minor, reserved_minor,
                   (refundable_minor - refunded_minor - reserved_minor) AS available_refund_minor
            FROM order_items WHERE tenant=? AND order_id=? ORDER BY id
            """, tenant, orderId);
        long confirmed = 0;
        long reserved = 0;
        for (var item : items) {
            confirmed += num(item, "refunded_minor");
            reserved += num(item, "reserved_minor");
        }
        long paid = num(order, "total_minor");
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("order_id", orderId);
        result.put("currency", order.get("currency"));
        result.put("paid_amount_minor", paid);
        result.put("confirmed_refunded_minor", confirmed);
        result.put("reserved_refund_minor", reserved);
        result.put("available_refund_minor", paid - confirmed - reserved);
        result.put("items", items);
        return result;
    }
}
