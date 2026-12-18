package dev.nexus.commerce;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.*;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * Transactional Outbox Publisher & Inbox Idempotent Consumer (P3.4.10 / P3.4.11).
 *
 * Guarantees atomic persistence of business state + outbox_events in the same PostgreSQL transaction,
 * at-least-once delivery via FOR UPDATE SKIP LOCKED, and exact-once local consumer application
 * via inbox_records(tenant, consumer_id, event_id) + aggregate_version out-of-order guard.
 */
@Service
@ConditionalOnProperty(name = "nexus.mode", havingValue = "commerce", matchIfMissing = true)
class TransactionalOutboxService {
    private static final Logger LOG = LoggerFactory.getLogger(TransactionalOutboxService.class);
    static final String DEFAULT_CONSUMER = "commerce-audit-consumer";

    private final JdbcTemplate db;
    private final ResourceCoordinator coordinator;
    private final ObjectMapper json;
    private final TransactionTemplate tx;

    TransactionalOutboxService(
        JdbcTemplate db,
        ResourceCoordinator coordinator,
        ObjectMapper json,
        PlatformTransactionManager manager
    ) {
        this.db = db;
        this.coordinator = coordinator;
        this.json = json;
        this.tx = new TransactionTemplate(manager);
    }

    private String encode(Object value) {
        try { return json.writeValueAsString(value); }
        catch (JsonProcessingException failure) { throw new IllegalStateException(failure); }
    }

    private static String s(Map<String, Object> row, String key) {
        return Objects.toString(row.get(key), "");
    }

    private static long n(Map<String, Object> row, String key) {
        return ((Number) row.get(key)).longValue();
    }

    /**
     * Append an outbox event INSIDE the caller's existing PostgreSQL business transaction.
     * If the business transaction rolls back, this outbox row rolls back atomically.
     */
    String append(
        String tenant,
        String aggregateType,
        String aggregateId,
        long aggregateVersion,
        String eventType,
        Map<String, Object> payload
    ) {
        String eventId = "evt-" + UUID.randomUUID();
        db.update("""
            INSERT INTO outbox_events(
                tenant, event_id, aggregate_type, aggregate_id, aggregate_version,
                event_type, payload, status, attempt_count, next_attempt_at
            ) VALUES (?, ?, ?, ?, ?, ?, CAST(? AS jsonb), 'PENDING', 0, now())
            """, tenant, eventId, aggregateType, aggregateId, aggregateVersion, eventType, encode(payload));
        return eventId;
    }

    /**
     * Claim and publish due outbox events to the idempotent consumer.
     * When simulateCrashBeforeConfirm=true (test-only), delivers to consumer and intentionally
     * aborts BEFORE marking outbox_events='PUBLISHED' to verify redelivery + Inbox deduplication (Demo 4).
     */
    Map<String, Object> publishDue(String tenant, boolean simulateCrashBeforeConfirm) {
        List<Map<String, Object>> deliveries = new ArrayList<>();
        int deliveredCount = 0;
        int duplicateCount = 0;

        for (int i = 0; i < 50; i++) {
            Map<String, Object> claimed = tx.execute(st -> {
                var rows = db.queryForList("""
                    SELECT event_id, aggregate_type, aggregate_id, aggregate_version, event_type, payload::text AS payload_json, attempt_count
                    FROM outbox_events
                    WHERE tenant=? AND status IN ('PENDING', 'CLAIMED') AND next_attempt_at <= now()
                    ORDER BY created_at ASC
                    LIMIT 1
                    FOR UPDATE SKIP LOCKED
                    """, tenant);
                if (rows.isEmpty()) return null;
                var row = rows.getFirst();
                db.update("""
                    UPDATE outbox_events
                    SET status='CLAIMED', attempt_count=attempt_count+1, next_attempt_at=now() + interval '1 second'
                    WHERE tenant=? AND event_id=?
                    """, tenant, row.get("event_id"));
                return row;
            });
            if (claimed == null) break;

            String eventId = s(claimed, "event_id");
            Map<String, Object> consumeResult = consumeEvent(
                tenant,
                DEFAULT_CONSUMER,
                eventId,
                s(claimed, "aggregate_id"),
                n(claimed, "aggregate_version"),
                s(claimed, "event_type")
            );
            deliveredCount++;
            if (Boolean.TRUE.equals(consumeResult.get("duplicate"))) {
                duplicateCount++;
            }

            if (simulateCrashBeforeConfirm) {
                // Leave outbox_events in PENDING with immediate retry so restart redelivers it!
                tx.executeWithoutResult(st -> db.update("""
                    UPDATE outbox_events
                    SET status='PENDING', next_attempt_at=now(), last_error='SIMULATED_CRASH_BEFORE_PUBLISH_CONFIRM'
                    WHERE tenant=? AND event_id=?
                    """, tenant, eventId));
                deliveries.add(Map.of("event_id", eventId, "consumed", consumeResult, "confirmed_published", false));
                break;
            }

            tx.executeWithoutResult(st -> db.update("""
                UPDATE outbox_events
                SET status='PUBLISHED', published_at=now(), last_error=NULL
                WHERE tenant=? AND event_id=?
                """, tenant, eventId));
            deliveries.add(Map.of("event_id", eventId, "consumed", consumeResult, "confirmed_published", true));
        }

        LOG.info("outbox.publish tenant={} delivered={} duplicates={} simulated_crash={}",
            tenant, deliveredCount, duplicateCount, simulateCrashBeforeConfirm);
        return Map.of(
            "delivered_count", deliveredCount,
            "duplicate_count", duplicateCount,
            "simulated_crash_before_confirm", simulateCrashBeforeConfirm,
            "deliveries", deliveries
        );
    }

    /**
     * Idempotent Consumer + Inbox deduplication + Aggregate Version out-of-order protection (P3.4.11).
     */
    Map<String, Object> consumeEvent(
        String tenant,
        String consumerId,
        String eventId,
        String aggregateId,
        long aggregateVersion,
        String eventType
    ) {
        return tx.execute(st -> {
            var existing = db.queryForList(
                "SELECT processing_status, result_reference FROM inbox_records WHERE tenant=? AND consumer_id=? AND event_id=?",
                tenant, consumerId, eventId
            );
            if (!existing.isEmpty()) {
                coordinator.recordEvent(tenant, "INBOX_DUPLICATE_EVENT", aggregateId, null, consumerId, aggregateVersion, eventId);
                return Map.of(
                    "event_id", eventId,
                    "duplicate", true,
                    "processing_status", existing.getFirst().get("processing_status"),
                    "applied", false
                );
            }

            Long maxSeen = db.queryForObject(
                "SELECT COALESCE(MAX(aggregate_version), 0)::bigint FROM inbox_records WHERE tenant=? AND consumer_id=? AND aggregate_id=?",
                Long.class, tenant, consumerId, aggregateId
            );
            if (aggregateVersion < Objects.requireNonNull(maxSeen)) {
                db.update("""
                    INSERT INTO inbox_records(tenant, consumer_id, event_id, aggregate_id, aggregate_version, event_type, processing_status, result_reference)
                    VALUES (?, ?, ?, ?, ?, ?, 'IGNORED_STALE', 'stale_version')
                    """, tenant, consumerId, eventId, aggregateId, aggregateVersion, eventType);
                return Map.of(
                    "event_id", eventId,
                    "duplicate", false,
                    "processing_status", "IGNORED_STALE",
                    "applied", false
                );
            }

            db.update("""
                INSERT INTO inbox_records(tenant, consumer_id, event_id, aggregate_id, aggregate_version, event_type, processing_status, result_reference)
                VALUES (?, ?, ?, ?, ?, ?, 'PROCESSED', ?)
                """, tenant, consumerId, eventId, aggregateId, aggregateVersion, eventType, "audit:" + eventId);
            db.update("""
                INSERT INTO consumer_audit_log(tenant, consumer_id, event_id, aggregate_id, aggregate_version, event_type)
                VALUES (?, ?, ?, ?, ?, ?)
                """, tenant, consumerId, eventId, aggregateId, aggregateVersion, eventType);

            return Map.of(
                "event_id", eventId,
                "duplicate", false,
                "processing_status", "PROCESSED",
                "applied", true
            );
        });
    }

    List<Map<String, Object>> listOutbox(String tenant) {
        return db.queryForList(
            "SELECT event_id, aggregate_type, aggregate_id, aggregate_version, event_type, status, attempt_count, last_error, created_at, published_at FROM outbox_events WHERE tenant=? ORDER BY created_at DESC LIMIT 100",
            tenant
        );
    }

    Map<String, Object> listInbox(String tenant) {
        var inbox = db.queryForList(
            "SELECT * FROM inbox_records WHERE tenant=? ORDER BY processed_at DESC LIMIT 100",
            tenant
        );
        var audit = db.queryForList(
            "SELECT * FROM consumer_audit_log WHERE tenant=? ORDER BY applied_at DESC LIMIT 100",
            tenant
        );
        return Map.of("inbox_count", inbox.size(), "applied_count", audit.size(), "inbox", inbox, "applied", audit);
    }
}
