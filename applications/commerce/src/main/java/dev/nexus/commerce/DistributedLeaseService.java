package dev.nexus.commerce;

import java.util.*;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * Distributed Lease & Fencing Token Manager (P3.4.04 / P3.4.05).
 *
 * Uses PostgreSQL server clock (now()) for authoritative lease expiration.
 * Lease expiration NEVER authorizes blind payment retry; takeover increments
 * ownership_epoch and conservatively transitions/keeps the effect in UNKNOWN
 * for P3.2 Recovery Policy evaluation.
 *
 * Stale owners cannot overwrite newer epochs, but can submit late external evidence
 * through controlled reconciliation_evidence ingress without losing business facts.
 */
@Service
@ConditionalOnProperty(name = "nexus.mode", havingValue = "commerce", matchIfMissing = true)
class DistributedLeaseService {
    private static final Logger LOG = LoggerFactory.getLogger(DistributedLeaseService.class);
    static final int DEFAULT_LEASE_SECONDS = 30;

    private final JdbcTemplate db;
    private final Commerce commerce;
    private final ResourceCoordinator coordinator;
    private final ReconciliationEvidenceService evidenceService;
    private final TransactionTemplate tx;

    DistributedLeaseService(
        JdbcTemplate db,
        Commerce commerce,
        ResourceCoordinator coordinator,
        ReconciliationEvidenceService evidenceService,
        PlatformTransactionManager manager
    ) {
        this.db = db;
        this.commerce = commerce;
        this.coordinator = coordinator;
        this.evidenceService = evidenceService;
        this.tx = new TransactionTemplate(manager);
    }

    private static String s(Map<String, Object> row, String key) {
        return Objects.toString(row.get(key), "");
    }

    private static long n(Map<String, Object> row, String key) {
        return ((Number) row.get(key)).longValue();
    }

    /**
     * Persist or update execution_leases inside Transaction B / Safe Retry when ownership is acquired.
     */
    void recordAcquisition(String tenant, String effectId, String ownerId, String ownerType, long epoch, int leaseSeconds) {
        int seconds = Math.max(1, leaseSeconds);
        String type = Set.of("AGENT_RUN", "RECOVERY_WORKER", "AUTOMATION_WORKER", "AUTHORIZED_OPERATOR").contains(ownerType)
            ? ownerType : "AGENT_RUN";
        db.update("""
            INSERT INTO execution_leases(
                tenant, effect_id, owner_id, owner_type, ownership_epoch,
                acquired_at, lease_until, heartbeat_at, version
            ) VALUES (?, ?, ?, ?, ?, now(), now() + (? * interval '1 second'), now(), 1)
            ON CONFLICT (tenant, effect_id) DO UPDATE SET
                owner_id = excluded.owner_id,
                owner_type = excluded.owner_type,
                ownership_epoch = excluded.ownership_epoch,
                acquired_at = now(),
                lease_until = now() + (? * interval '1 second'),
                heartbeat_at = now(),
                version = execution_leases.version + 1
            """, tenant, effectId, ownerId, type, epoch, seconds, seconds);
    }

    Map<String, Object> inspect(Identity.Actor actor, String effectId) {
        var effect = commerce.one("EFFECT_NOT_FOUND",
            "SELECT order_id FROM transaction_effects WHERE tenant=? AND id=?", actor.tenant(), effectId);
        commerce.order(actor, s(effect, "order_id"));
        var rows = db.queryForList("""
            SELECT *, (lease_until <= now()) AS expired
            FROM execution_leases WHERE tenant=? AND effect_id=?
            """, actor.tenant(), effectId);
        if (rows.isEmpty()) {
            return Map.of("effect_id", effectId, "lease_present", false);
        }
        Map<String, Object> out = new LinkedHashMap<>(rows.getFirst());
        out.put("lease_present", true);
        return out;
    }

    /**
     * Heartbeat renewal: succeeds ONLY for the active (owner_id, ownership_epoch) before expiry.
     */
    Map<String, Object> renew(Identity.Actor actor, String effectId, String ownerId, long expectedEpoch, int leaseSeconds) {
        int seconds = Math.max(1, Math.min(300, leaseSeconds <= 0 ? DEFAULT_LEASE_SECONDS : leaseSeconds));
        try {
            return tx.execute(st -> {
                var effect = commerce.one("EFFECT_NOT_FOUND",
                    "SELECT order_id FROM transaction_effects WHERE tenant=? AND id=?", actor.tenant(), effectId);
                commerce.order(actor, s(effect, "order_id"));
                int updated = db.update("""
                    UPDATE execution_leases
                    SET lease_until = now() + (? * interval '1 second'),
                        heartbeat_at = now(),
                        version = version + 1
                    WHERE tenant=? AND effect_id=? AND owner_id=? AND ownership_epoch=? AND lease_until > now()
                    """, seconds, actor.tenant(), effectId, ownerId, expectedEpoch);
                if (updated != 1) {
                    throw ApiError.conflict("STALE_EXECUTION_OWNER");
                }
                db.update("""
                    UPDATE transaction_effects
                    SET lease_expires_at = now() + (? * interval '1 second'), updated_at = now()
                    WHERE tenant=? AND id=? AND execution_owner=? AND ownership_epoch=?
                    """, seconds, actor.tenant(), effectId, ownerId, expectedEpoch);
                return inspect(actor, effectId);
            });
        } catch (ApiError conflict) {
            if ("STALE_EXECUTION_OWNER".equals(conflict.code)) {
                coordinator.recordEvent(actor.tenant(), "STALE_OWNER_REJECTED", effectId, null, ownerId, expectedEpoch, "LEASE_RENEW_REJECTED");
            }
            throw conflict;
        }
    }

    /**
     * Take over an EXPIRED lease (using PostgreSQL now() clock).
     * Monotonically increments ownership_epoch and NEVER authorizes blind external payment retry;
     * if effect is still EXECUTING, conservatively transitions it to UNKNOWN for Reconciliation.
     */
    Map<String, Object> takeoverExpired(
        Identity.Actor actor,
        String effectId,
        String newOwnerId,
        String newOwnerType,
        int leaseSeconds
    ) {
        if (actor.role() != Identity.Role.ADMIN && !actor.transaction()) {
            throw ApiError.denied();
        }
        int seconds = Math.max(1, Math.min(300, leaseSeconds <= 0 ? DEFAULT_LEASE_SECONDS : leaseSeconds));
        String type = Set.of("AGENT_RUN", "RECOVERY_WORKER", "AUTOMATION_WORKER", "AUTHORIZED_OPERATOR").contains(newOwnerType)
            ? newOwnerType : "RECOVERY_WORKER";

        return tx.execute(st -> {
            var effect = commerce.one("EFFECT_NOT_FOUND",
                "SELECT * FROM transaction_effects WHERE tenant=? AND id=? FOR UPDATE", actor.tenant(), effectId);
            commerce.order(actor, s(effect, "order_id"));
            var leaseRows = db.queryForList("""
                SELECT *, (lease_until <= now()) AS expired
                FROM execution_leases WHERE tenant=? AND effect_id=? FOR UPDATE
                """, actor.tenant(), effectId);
            if (leaseRows.isEmpty()) {
                throw ApiError.missing("LEASE_NOT_FOUND");
            }
            var lease = leaseRows.getFirst();
            if (!Boolean.TRUE.equals(lease.get("expired"))) {
                coordinator.recordEvent(actor.tenant(), "OWNERSHIP_CONFLICT", effectId, null, newOwnerId, n(lease, "ownership_epoch"), "LEASE_NOT_EXPIRED");
                throw ApiError.conflict("LEASE_STILL_ACTIVE");
            }
            long oldEpoch = n(lease, "ownership_epoch");
            long newEpoch = Math.max(oldEpoch, n(effect, "ownership_epoch")) + 1;

            coordinator.recordEvent(actor.tenant(), "LEASE_EXPIRED", effectId, null, s(lease, "owner_id"), oldEpoch, "EXPIRED_TAKEOVER_BY:" + newOwnerId);

            db.update("""
                UPDATE execution_leases
                SET owner_id=?, owner_type=?, ownership_epoch=?,
                    acquired_at=now(), lease_until=now() + (? * interval '1 second'),
                    heartbeat_at=now(), version=version+1
                WHERE tenant=? AND effect_id=? AND ownership_epoch=?
                """, newOwnerId, type, newEpoch, seconds, actor.tenant(), effectId, oldEpoch);

            String currentStatus = s(effect, "status");
            if ("EXECUTING".equals(currentStatus)) {
                // Conservative fencing: lease expiry never proves external call didn't happen!
                db.update("""
                    UPDATE transaction_effects
                    SET status='UNKNOWN', certainty='UNKNOWN',
                        execution_owner=?, ownership_epoch=?,
                        lease_expires_at=now() + (? * interval '1 second'),
                        error_code='LEASE_EXPIRED_TAKEOVER',
                        version=version+1, updated_at=now()
                    WHERE tenant=? AND id=? AND ownership_epoch=?
                    """, newOwnerId, newEpoch, seconds, actor.tenant(), effectId, n(effect, "ownership_epoch"));
                db.update("""
                    UPDATE resource_reservations
                    SET status='HELD_FOR_RECONCILIATION', version=version+1, updated_at=now()
                    WHERE tenant=? AND effect_id=? AND status='RESERVED'
                    """, actor.tenant(), effectId);
                db.update("""
                    UPDATE business_intents SET status='UNRESOLVED', updated_at=now()
                    WHERE tenant=? AND id=? AND status='EXECUTING'
                    """, actor.tenant(), s(effect, "intent_id"));
            } else {
                db.update("""
                    UPDATE transaction_effects
                    SET execution_owner=?, ownership_epoch=?,
                        lease_expires_at=now() + (? * interval '1 second'),
                        version=version+1, updated_at=now()
                    WHERE tenant=? AND id=?
                    """, newOwnerId, newEpoch, seconds, actor.tenant(), effectId);
            }

            LOG.info("transaction.lease.takeover effect={} old_epoch={} new_epoch={} new_owner={}",
                effectId, oldEpoch, newEpoch, newOwnerId);
            return inspect(actor, effectId);
        });
    }

    /**
     * Controlled late-evidence submission from a stale owner (P3.4.05).
     * Rejects direct state mutation by stale epoch (records STALE_OWNER_REJECTED),
     * while safely persisting the late external receipt into reconciliation_evidence
     * so the current legal owner / Recovery Engine can verify & finalize it.
     */
    Map<String, Object> submitLateEvidence(
        Identity.Actor actor,
        String effectId,
        String staleOwnerId,
        long staleEpoch,
        String externalRefundId,
        long amountMinor,
        String currency,
        String providerStatus
    ) {
        return tx.execute(st -> {
            var effect = commerce.one("EFFECT_NOT_FOUND",
                "SELECT * FROM transaction_effects WHERE tenant=? AND id=? FOR UPDATE", actor.tenant(), effectId);
            commerce.order(actor, s(effect, "order_id"));
            var intent = commerce.one("INVALID_INTENT",
                "SELECT * FROM business_intents WHERE tenant=? AND id=?", actor.tenant(), s(effect, "intent_id"));

            long currentEpoch = n(effect, "ownership_epoch");
            boolean isStale = staleEpoch < currentEpoch || !staleOwnerId.equals(effect.get("execution_owner"));
            if (isStale) {
                coordinator.recordEvent(actor.tenant(), "STALE_OWNER_REJECTED", effectId, null, staleOwnerId, staleEpoch,
                    "LATE_EVIDENCE_FENCED:current_epoch=" + currentEpoch);
            }

            var ev = evidenceService.validateAndPersistRecord(
                actor.tenant(), effectId, s(effect, "provider"), s(effect, "provider_account_ref"),
                "ORIGINAL_RESPONSE", "late-owner:" + staleOwnerId + ":epoch=" + staleEpoch,
                s(effect, "request_fingerprint"), s(effect, "merchant_reference"), s(intent, "payment_id"),
                n(effect, "amount_minor"), s(effect, "currency"),
                actor.tenant(), s(intent, "payment_id"), s(effect, "merchant_reference"),
                externalRefundId, amountMinor, currency, providerStatus, null
            );

            Map<String, Object> out = new LinkedHashMap<>();
            out.put("effect_id", effectId);
            out.put("stale_owner_fenced", isStale);
            out.put("state_mutation_allowed", !isStale);
            out.put("current_ownership_epoch", currentEpoch);
            out.put("evidence_preserved", true);
            out.put("evidence_id", ev.evidenceId());
            out.put("evidence_certainty", ev.certaintyClassification());
            return out;
        });
    }
}
