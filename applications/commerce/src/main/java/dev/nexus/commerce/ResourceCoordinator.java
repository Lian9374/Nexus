package dev.nexus.commerce;

import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

/**
 * Shared business resource coordination and deterministic lock ordering (P3.4.02 / P3.4.03).
 *
 * Enforces a consistent lock acquisition order across all write paths to prevent deadlocks:
 *   1. commerce_payment_refs (PAYMENT)
 *   2. orders (ORDER)
 *   3. order_items (ORDER_ITEM)
 *   4. return_requests (RETURN_LINE)
 *
 * Never holds database locks across remote HTTP calls.
 */
@Service
@ConditionalOnProperty(name = "nexus.mode", havingValue = "commerce", matchIfMissing = true)
class ResourceCoordinator {
    enum ResourceType {
        ORDER,
        ORDER_ITEM,
        RETURN_LINE,
        PAYMENT,
        REFUND_OBLIGATION
    }

    record ResourceKey(String tenant_id, ResourceType resource_type, String resource_id, String scope) {
        String canonical() {
            return tenant_id + ":" + resource_type.name() + ":" + resource_id + ":" + scope;
        }
    }

    private final JdbcTemplate db;

    ResourceCoordinator(JdbcTemplate db) {
        this.db = db;
    }

    /**
     * Acquire deterministic PostgreSQL row locks for a refund operation inside a local transaction.
     */
    void lockRefundHierarchy(String tenant, String orderId, String itemId, String returnId) {
        // 1. Payment ref lock (if present)
        db.queryForList(
            "SELECT payment_id FROM commerce_payment_refs WHERE tenant=? AND order_id=? FOR UPDATE",
            tenant, orderId
        );
        // 2. Order lock
        db.queryForList(
            "SELECT id FROM orders WHERE tenant=? AND id=? FOR UPDATE",
            tenant, orderId
        );
        // 3. Order item lock
        if (itemId != null && !itemId.isBlank()) {
            db.queryForList(
                "SELECT id FROM order_items WHERE tenant=? AND order_id=? AND id=? FOR UPDATE",
                tenant, orderId, itemId
            );
        }
        // 4. Return line lock
        if (returnId != null && !returnId.isBlank()) {
            db.queryForList(
                "SELECT id FROM return_requests WHERE tenant=? AND id=? FOR UPDATE",
                tenant, returnId
            );
        }
    }

    void recordEvent(String tenant, String kind, String effectId, String resourceKey, String ownerId, Long epoch, String detail) {
        db.update("""
            INSERT INTO coordination_events(tenant, event_kind, effect_id, resource_key, owner_id, ownership_epoch, detail)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """, tenant, kind, effectId, resourceKey, ownerId, epoch, detail);
    }
}
