package dev.nexus.commerce;

import java.sql.Timestamp;
import java.time.Duration;
import java.time.Instant;
import java.util.Map;
import java.util.Objects;
import java.util.UUID;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

/**
 * Basic execution ownership control for transaction effects.
 * Guarantees at most one active execution owner per effect via PostgreSQL row locks,
 * CAS on (status, version), monotonic ownership_epoch, and lease metadata.
 *
 * Lease expiration NEVER authorizes automatic external refund retry; it only
 * indicates the prior owner may have lost liveness and requires inspection/reconciliation.
 */
@Service
@ConditionalOnProperty(name = "nexus.mode", havingValue = "commerce", matchIfMissing = true)
class ExecutionOwnershipService {
    static final Duration DEFAULT_LEASE = Duration.ofSeconds(30);

    record Lease(String ownerId, long epoch, long version, int attemptNumber, Instant expiresAt) {}

    private final JdbcTemplate db;
    private final String instanceId = "tx-node-" + UUID.randomUUID().toString().substring(0, 8);

    ExecutionOwnershipService(JdbcTemplate db) {
        this.db = db;
    }

    String newOwnerId(String executionRef) {
        if (executionRef != null && !executionRef.isBlank()) {
            return instanceId + ":" + executionRef;
        }
        return instanceId + ":" + Thread.currentThread().threadId() + ":" + UUID.randomUUID().toString().substring(0, 8);
    }

    /**
     * Atomically acquire execution ownership for a PREPARED effect using CAS on (status, version).
     * Must be invoked inside Transaction B after locking the order/effect.
     */
    Lease acquire(String tenant, String effectId, String ownerId, long expectedVersion, Duration leaseDuration) {
        Duration duration = leaseDuration == null ? DEFAULT_LEASE : leaseDuration;
        Instant expiresAt = Instant.now().plus(duration);
        int updated = db.update("""
            UPDATE transaction_effects
            SET status = 'EXECUTING',
                certainty = 'UNKNOWN',
                execution_owner = ?,
                ownership_epoch = ownership_epoch + 1,
                lease_expires_at = ?,
                attempt_count = attempt_count + 1,
                version = version + 1,
                updated_at = now()
            WHERE tenant = ? AND id = ? AND status = 'PREPARED' AND version = ?
            """, ownerId, Timestamp.from(expiresAt), tenant, effectId, expectedVersion);
        if (updated != 1) {
            throw ApiError.conflict("EXECUTION_OWNERSHIP_CONFLICT");
        }
        var row = db.queryForMap(
            "SELECT execution_owner, ownership_epoch, version, attempt_count, lease_expires_at FROM transaction_effects WHERE tenant=? AND id=?",
            tenant, effectId
        );
        return new Lease(
            Objects.toString(row.get("execution_owner")),
            ((Number) row.get("ownership_epoch")).longValue(),
            ((Number) row.get("version")).longValue(),
            ((Number) row.get("attempt_count")).intValue(),
            ((Timestamp) row.get("lease_expires_at")).toInstant()
        );
    }

    /**
     * Atomically acquire execution ownership for a Safe Retry of an UNKNOWN / RECONCILIATION_REQUIRED
     * effect (P3.2.08), using CAS on (status, version) and monotonically incrementing ownership_epoch.
     */
    Lease acquireForSafeRetry(String tenant, String effectId, String ownerId, long expectedVersion, Duration leaseDuration) {
        Duration duration = leaseDuration == null ? DEFAULT_LEASE : leaseDuration;
        Instant expiresAt = Instant.now().plus(duration);
        int updated = db.update("""
            UPDATE transaction_effects
            SET status = 'EXECUTING',
                certainty = 'UNKNOWN',
                execution_owner = ?,
                ownership_epoch = ownership_epoch + 1,
                lease_expires_at = ?,
                attempt_count = attempt_count + 1,
                version = version + 1,
                updated_at = now()
            WHERE tenant = ? AND id = ?
              AND status IN ('UNKNOWN', 'RECONCILIATION_REQUIRED')
              AND version = ?
            """, ownerId, Timestamp.from(expiresAt), tenant, effectId, expectedVersion);
        if (updated != 1) {
            throw ApiError.conflict("EXECUTION_OWNERSHIP_CONFLICT");
        }
        var row = db.queryForMap(
            "SELECT execution_owner, ownership_epoch, version, attempt_count, lease_expires_at FROM transaction_effects WHERE tenant=? AND id=?",
            tenant, effectId
        );
        return new Lease(
            Objects.toString(row.get("execution_owner")),
            ((Number) row.get("ownership_epoch")).longValue(),
            ((Number) row.get("version")).longValue(),
            ((Number) row.get("attempt_count")).intValue(),
            ((Timestamp) row.get("lease_expires_at")).toInstant()
        );
    }

    /**
     * Verify that the caller still holds active ownership (owner_id + ownership_epoch)
     * and the effect is still EXECUTING before recording external outcome.
     * Prevents stale/late owners from overwriting newer state (F08 protection).
     */
    void verifyActiveOwner(String tenant, String effectId, String ownerId, long expectedEpoch) {
        var rows = db.queryForList(
            "SELECT status, execution_owner, ownership_epoch FROM transaction_effects WHERE tenant=? AND id=? FOR UPDATE",
            tenant, effectId
        );
        if (rows.isEmpty()) {
            throw ApiError.missing("EFFECT_NOT_FOUND");
        }
        Map<String, Object> row = rows.getFirst();
        String status = Objects.toString(row.get("status"));
        String currentOwner = Objects.toString(row.get("execution_owner"), "");
        long currentEpoch = ((Number) row.get("ownership_epoch")).longValue();
        if (!"EXECUTING".equals(status) || !ownerId.equals(currentOwner) || currentEpoch != expectedEpoch) {
            throw ApiError.conflict("STALE_EXECUTION_OWNER");
        }
    }

    boolean isLeaseExpired(Map<String, Object> effectRow) {
        Object raw = effectRow.get("lease_expires_at");
        if (raw instanceof Timestamp ts) {
            return !ts.toInstant().isAfter(Instant.now());
        }
        return false;
    }
}
