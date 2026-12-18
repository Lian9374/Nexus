package dev.nexus.commerce;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Objects;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * Unified Transaction Coordinator (P3.4.01 / Transaction Engine v1.0).
 * Single authoritative entry converging Intent Resolution, Durable Execution,
 * Distributed Lease / Fencing, Reconciliation, Outbox, and Compensation Contract.
 */
@Service
@ConditionalOnProperty(name = "nexus.mode", havingValue = "commerce", matchIfMissing = true)
class TransactionCoordinator {
    private final JdbcTemplate db;
    private final Commerce commerce;
    private final IntentResolver intentResolver;
    private final RefundTransactions transactions;
    private final ResourceReservationService reservations;
    private final DistributedLeaseService leases;
    private final TransactionalOutboxService outbox;
    private final CompensationContract compensation;
    private final TransactionTemplate tx;

    TransactionCoordinator(
        JdbcTemplate db,
        Commerce commerce,
        IntentResolver intentResolver,
        RefundTransactions transactions,
        ResourceReservationService reservations,
        DistributedLeaseService leases,
        TransactionalOutboxService outbox,
        CompensationContract compensation,
        PlatformTransactionManager manager
    ) {
        this.db = db;
        this.commerce = commerce;
        this.intentResolver = intentResolver;
        this.transactions = transactions;
        this.reservations = reservations;
        this.leases = leases;
        this.outbox = outbox;
        this.compensation = compensation;
        this.tx = new TransactionTemplate(manager);
    }

    /**
     * Unified entry for Automation Worker C (process_approved_refund by proposal_id)
     * sharing the exact same canonical identity, intent registry, and effect ledger
     * as execute_refund and refund_return_line.
     */
    Map<String, Object> processApprovedRefund(
        Identity.Actor actor,
        String proposalId,
        String sessionRef,
        RefundTransactions.Audit audit
    ) {
        return intentResolver.executeViaTool(actor, new IntentResolver.ResolveRequest(
            "process_approved_refund", null, proposalId, null, null, null, null, null, null, null, sessionRef
        ), audit);
    }

    /**
     * Local cancellation & reservation release for a PREPARED effect (attempt_count=0 ONLY).
     * Explicitly documented as local cancellation prior to external dispatch, NOT external compensation.
     */
    Map<String, Object> cancelPrepared(Identity.Actor actor, String effectId, RefundTransactions.Audit audit) {
        Identity.requireRole(actor, Identity.Role.CUSTOMER, Identity.Role.ADMIN);
        return tx.execute(st -> {
            var initial = commerce.one("EFFECT_NOT_FOUND",
                "SELECT * FROM transaction_effects WHERE tenant=? AND id=?", actor.tenant(), effectId);
            String orderId = Objects.toString(initial.get("order_id"));
            transactions.lockOrder(actor, orderId);
            var effect = commerce.one("EFFECT_NOT_FOUND",
                "SELECT * FROM transaction_effects WHERE tenant=? AND id=? FOR UPDATE", actor.tenant(), effectId);
            if (!"PREPARED".equals(effect.get("status")) || ((Number) effect.get("attempt_count")).intValue() != 0) {
                throw ApiError.conflict("CANNOT_CANCEL_DISPATCHED_EFFECT");
            }
            reservations.release(actor.tenant(), effectId);
            String intentId = Objects.toString(effect.get("intent_id"));
            db.update("""
                UPDATE transaction_effects
                SET status='NO_EFFECT_CONFIRMED', certainty='NO_EFFECT_CONFIRMED',
                    local_finalization_state='COMPLETED', error_code='LOCAL_PREPARED_CANCELLED',
                    attempt_count=1, version=version+1, updated_at=now()
                WHERE tenant=? AND id=? AND status='PREPARED'
                """, actor.tenant(), effectId);
            db.update("UPDATE business_intents SET status='CANCELLED', updated_at=now() WHERE tenant=? AND id=?",
                actor.tenant(), intentId);
            db.update("UPDATE business_identity_registry SET status='SUPERSEDED', updated_at=now() WHERE tenant=? AND intent_id=?",
                actor.tenant(), intentId);
            transactions.recordEvent(actor.tenant(), effectId, "NO_EFFECT_CONFIRMED", "LOCAL_PREPARED_CANCELLED",
                audit, null, null, null, null, "NO_EFFECT_CONFIRMED", "LOCAL_CANCEL_RESERVATION");
            outbox.append(actor.tenant(), "EFFECT", effectId, ((Number) effect.get("version")).longValue() + 1,
                "RESOURCE_RESERVATION_RELEASED",
                Map.of("effect_id", effectId, "intent_id", intentId, "reason", "LOCAL_PREPARED_CANCELLED"));
            Map<String, Object> out = new LinkedHashMap<>();
            out.put("cancelled_locally", true);
            out.put("is_external_compensation", false);
            out.put("effect", transactions.effect(actor, effectId));
            return out;
        });
    }

    Map<String, Object> inspectTransaction(Identity.Actor actor, String effectId) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("effect", transactions.effect(actor, effectId));
        out.put("lease", leases.inspect(actor, effectId));
        out.put("compensation_contract", compensation.evaluate(actor, effectId));
        return out;
    }
}
