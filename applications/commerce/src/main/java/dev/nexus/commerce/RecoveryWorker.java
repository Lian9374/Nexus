package dev.nexus.commerce;

import java.sql.Timestamp;
import java.time.Duration;
import java.time.Instant;
import java.util.*;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * Durable PostgreSQL Recovery Worker (P3.2.10).
 * Uses SELECT ... FOR UPDATE SKIP LOCKED for atomic job claiming, supports lease expiry
 * re-discovery after restart (never blindly re-executing external writes), and respects Stop Switch.
 */
@Service
@ConditionalOnProperty(name = "nexus.mode", havingValue = "commerce", matchIfMissing = true)
class RecoveryWorker {
    private static final Logger LOG = LoggerFactory.getLogger(RecoveryWorker.class);
    private static final Duration JOB_LEASE = Duration.ofSeconds(30);

    private final JdbcTemplate db;
    private final Commerce commerce;
    private final ReconciliationEngine reconciliation;
    private final TransactionTemplate tx;
    private final String workerId = "rworker-" + UUID.randomUUID().toString().substring(0, 8);

    RecoveryWorker(
        JdbcTemplate db,
        Commerce commerce,
        ReconciliationEngine reconciliation,
        PlatformTransactionManager manager
    ) {
        this.db = db;
        this.commerce = commerce;
        this.reconciliation = reconciliation;
        this.tx = new TransactionTemplate(manager);
    }

    Map<String, Object> getJob(Identity.Actor actor, String jobId) {
        var row = commerce.one(
            "RECOVERY_JOB_NOT_FOUND",
            "SELECT * FROM recovery_jobs WHERE tenant=? AND job_id=?",
            actor.tenant(), jobId
        );
        var effect = commerce.one(
            "EFFECT_NOT_FOUND",
            "SELECT order_id FROM transaction_effects WHERE tenant=? AND id=?",
            actor.tenant(), Objects.toString(row.get("effect_id"))
        );
        commerce.order(actor, Objects.toString(effect.get("order_id")));
        return row;
    }

    /**
     * Discover any unfinished UNKNOWN / FINALIZATION_PENDING effects lacking an active job,
     * enqueue deduplicated jobs, then claim and process due jobs (outside DB locks during HTTP calls).
     */
    Map<String, Object> runOnce(Identity.Actor actor, boolean ignoreScheduleForTest, RefundTransactions.Audit audit) {
        Identity.requireRole(actor, Identity.Role.ADMIN);
        String tenant = actor.tenant();

        // 1. Re-discover unfinished effects that do not yet have an active recovery job
        var orphans = db.queryForList("""
            SELECT e.id FROM transaction_effects e
            WHERE e.tenant=? AND e.status IN ('UNKNOWN','RECONCILIATION_REQUIRED','EXTERNAL_CONFIRMED','FINALIZATION_PENDING')
              AND NOT EXISTS (
                  SELECT 1 FROM recovery_jobs j
                  WHERE j.tenant=e.tenant AND j.effect_id=e.id
                    AND j.status IN ('PENDING','CLAIMED','RUNNING','WAITING_RETRY')
              )
            ORDER BY e.updated_at ASC LIMIT 50
            """, tenant);
        for (var orphan : orphans) {
            reconciliation.enqueueJobIfMissing(tenant, Objects.toString(orphan.get("id")), "RECONCILE");
        }

        // 2. Claim due jobs (or expired-lease RUNNING/CLAIMED jobs after worker restart)
        List<Map<String, Object>> processed = new ArrayList<>();
        for (int i = 0; i < 20; i++) {
            Map<String, Object> claimed = claimNext(tenant, ignoreScheduleForTest);
            if (claimed == null) break;
            String jobId = Objects.toString(claimed.get("job_id"));
            String effectId = Objects.toString(claimed.get("effect_id"));
            try {
                // Delegate to ReconciliationEngine (holds no DB lock across HTTP calls!)
                Map<String, Object> result = reconciliation.reconcile(actor, effectId, audit);
                processed.add(Map.of("job_id", jobId, "effect_id", effectId, "result", result));
            } catch (RuntimeException failure) {
                LOG.warn("transaction.recovery.worker job={} effect={} error={}", jobId, effectId, failure.getMessage());
                tx.executeWithoutResult(st -> db.update("""
                    UPDATE recovery_jobs
                    SET status='WAITING_RETRY', owner_id=NULL, lease_until=NULL,
                        next_execution_at=now()+interval '2 seconds',
                        last_error=?, updated_at=now()
                    WHERE tenant=? AND job_id=? AND status='RUNNING'
                    """, failure.getMessage(), tenant, jobId));
                processed.add(Map.of("job_id", jobId, "effect_id", effectId, "error", Objects.toString(failure.getMessage())));
            }
        }
        return Map.of(
            "worker_id", workerId,
            "stop_switch_active", reconciliation.isStopSwitchActive(),
            "processed_count", processed.size(),
            "processed", processed
        );
    }

    private Map<String, Object> claimNext(String tenant, boolean ignoreScheduleForTest) {
        return tx.execute(st -> {
            String dueClause = ignoreScheduleForTest
                ? "(status IN ('PENDING','WAITING_RETRY') OR (status IN ('CLAIMED','RUNNING') AND lease_until <= now()))"
                : "((status IN ('PENDING','WAITING_RETRY') AND next_execution_at <= now()) OR (status IN ('CLAIMED','RUNNING') AND lease_until <= now()))";
            var rows = db.queryForList("""
                SELECT job_id, effect_id, ownership_epoch FROM recovery_jobs
                WHERE tenant=? AND """ + dueClause + """
                ORDER BY next_execution_at ASC
                LIMIT 1
                FOR UPDATE SKIP LOCKED
                """, tenant);
            if (rows.isEmpty()) return null;
            var row = rows.getFirst();
            String jobId = Objects.toString(row.get("job_id"));
            Timestamp leaseUntil = Timestamp.from(Instant.now().plus(JOB_LEASE));
            int updated = db.update("""
                UPDATE recovery_jobs
                SET status='RUNNING',
                    owner_id=?,
                    lease_until=?,
                    ownership_epoch = ownership_epoch + 1,
                    updated_at = now()
                WHERE tenant=? AND job_id=?
                """, workerId, leaseUntil, tenant, jobId);
            return updated == 1 ? row : null;
        });
    }
}
