package dev.nexus.commerce;

import java.util.*;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

/**
 * Durable Recovery Inspector (P3.1.07).
 * Inspects unfinished effects after restart or via explicit management API, classifies
 * safe recovery boundaries, and performs idempotent local finalization without ever
 * blindly re-invoking external refund APIs for UNKNOWN/EXECUTING effects.
 */
@Service
@ConditionalOnProperty(name = "nexus.mode", havingValue = "commerce", matchIfMissing = true)
class RecoveryInspector {
    private static final Logger LOG = LoggerFactory.getLogger(RecoveryInspector.class);

    private final JdbcTemplate db;
    private final Commerce commerce;
    private final RefundTransactions transactions;
    private final ResourceReservationService reservations;
    private final ExecutionOwnershipService ownership;
    private final ProviderCapabilities providerCapabilities;

    RecoveryInspector(
        JdbcTemplate db,
        Commerce commerce,
        RefundTransactions transactions,
        ResourceReservationService reservations,
        ExecutionOwnershipService ownership,
        ProviderCapabilities providerCapabilities
    ) {
        this.db = db;
        this.commerce = commerce;
        this.transactions = transactions;
        this.reservations = reservations;
        this.ownership = ownership;
        this.providerCapabilities = providerCapabilities;
    }

    private static String s(Map<String, Object> row, String key) {
        return Objects.toString(row.get(key));
    }

    private static long n(Map<String, Object> row, String key) {
        return ((Number) row.get(key)).longValue();
    }

    Map<String, Object> inspectEffect(Identity.Actor actor, String effectId) {
        var row = commerce.one(
            "EFFECT_NOT_FOUND",
            "SELECT * FROM transaction_effects WHERE tenant=? AND id=?",
            actor.tenant(), effectId
        );
        commerce.order(actor, s(row, "order_id"));
        return classify(actor.tenant(), row);
    }

    Map<String, Object> inspectUnfinished(Identity.Actor actor) {
        if (actor.role() != Identity.Role.ADMIN && !actor.transaction()) {
            throw ApiError.denied();
        }
        var rows = db.queryForList("""
            SELECT * FROM transaction_effects
            WHERE tenant=? AND status IN (
                'PREPARED','EXECUTING','EXTERNAL_CONFIRMED','FINALIZING',
                'FINALIZATION_PENDING','UNKNOWN','RECONCILIATION_REQUIRED','MANUAL_REVIEW_REQUIRED'
            )
            ORDER BY updated_at ASC LIMIT 200
            """, actor.tenant());
        List<Map<String, Object>> inspections = rows.stream()
            .map(row -> classify(actor.tenant(), row))
            .toList();
        return Map.of("unfinished_count", inspections.size(), "effects", inspections);
    }

    Map<String, Object> classify(String tenant, Map<String, Object> effectRow) {
        String effectId = s(effectRow, "id");
        String state = s(effectRow, "status");
        String certainty = s(effectRow, "certainty");
        String localState = s(effectRow, "local_finalization_state");
        String providerId = Objects.toString(effectRow.get("provider"), ProviderCapabilities.PAYMENT_SANDBOX_ID);
        long attemptCount = n(effectRow, "attempt_count");
        boolean leaseExpired = ownership.isLeaseExpired(effectRow);

        var attempts = db.queryForList(
            "SELECT * FROM execution_attempts WHERE tenant=? AND effect_id=? ORDER BY attempt_number DESC LIMIT 1",
            tenant, effectId
        );
        Map<String, Object> lastAttempt = attempts.isEmpty() ? null : attempts.getFirst();
        var reservation = reservations.findByEffect(tenant, effectId);
        String reservationState = reservation == null ? "NONE" : s(reservation, "status");

        String classification;
        String allowedNextAction;
        List<String> requiredEvidence;

        switch (state) {
            case "PREPARED" -> {
                if (attemptCount == 0 && lastAttempt == null) {
                    classification = "PREPARED_SAFE_TO_EXECUTE";
                    allowedNextAction = "EXECUTE";
                    requiredEvidence = List.of("valid_approval", "active_reservation", "execution_ownership");
                } else {
                    classification = "EXECUTING_INDETERMINATE";
                    allowedNextAction = "MARK_UNKNOWN_FOR_RECONCILIATION";
                    requiredEvidence = List.of("provider_reconciliation_lookup");
                }
            }
            case "EXECUTING" -> {
                classification = "EXECUTING_INDETERMINATE";
                allowedNextAction = "MARK_UNKNOWN_FOR_RECONCILIATION";
                requiredEvidence = List.of("provider_reconciliation_lookup", "merchant_reference_match");
            }
            case "EXTERNAL_CONFIRMED" -> {
                classification = "EXTERNAL_CONFIRMED_PENDING_LOCAL";
                allowedNextAction = "FINALIZE_LOCAL";
                requiredEvidence = List.of("external_refund_id:" + effectRow.get("external_refund_id"));
            }
            case "FINALIZING", "FINALIZATION_PENDING" -> {
                classification = "FINALIZATION_PENDING_LOCAL";
                allowedNextAction = "FINALIZE_LOCAL";
                requiredEvidence = List.of("external_refund_id:" + effectRow.get("external_refund_id"));
            }
            case "COMMITTED" -> {
                classification = "COMMITTED_TERMINAL";
                allowedNextAction = "NONE_RETURN_RESULT";
                requiredEvidence = List.of();
            }
            case "UNKNOWN", "RECONCILIATION_REQUIRED" -> {
                classification = "UNKNOWN_RECONCILIATION_REQUIRED";
                allowedNextAction = "RECONCILE_EXTERNAL";
                requiredEvidence = List.of("provider_reconciliation_lookup", "merchant_reference:" + effectRow.get("merchant_reference"));
            }
            case "MANUAL_REVIEW_REQUIRED" -> {
                classification = "MANUAL_REVIEW_REQUIRED";
                allowedNextAction = "HUMAN_REVIEW";
                requiredEvidence = List.of("manual_review_id:" + effectRow.get("manual_review_id"));
            }
            default -> {
                classification = "NO_EFFECT_CONFIRMED_TERMINAL";
                allowedNextAction = "NONE_TERMINAL";
                requiredEvidence = List.of();
            }
        }

        Map<String, Object> report = new LinkedHashMap<>();
        report.put("effect_id", effectId);
        report.put("intent_id", effectRow.get("intent_id"));
        report.put("order_id", effectRow.get("order_id"));
        report.put("current_state", state);
        report.put("last_execution_attempt", lastAttempt);
        report.put("external_effect_certainty", certainty);
        report.put("local_finalization_state", localState);
        report.put("resource_reservation_state", reservationState);
        report.put("lease_expired", leaseExpired);
        report.put("recovery_classification", classification);
        report.put("allowed_next_action", allowedNextAction);
        report.put("required_evidence", requiredEvidence);
        report.put("provider_capabilities", providerCapabilities.asMap(providerId));
        return report;
    }

    /**
     * Explicit controlled recovery entry:
     * - EXTERNAL_CONFIRMED / FINALIZING / FINALIZATION_PENDING -> idempotent Local Finalization (NO payment API call)
     * - EXECUTING -> conservatively mark UNKNOWN (NO payment retry; reservation held)
     * - COMMITTED -> return existing committed view
     * - UNKNOWN / RECONCILIATION_REQUIRED -> return inspection without retrying payment
     * - PREPARED -> return inspection (caller may invoke normal execute if authorized)
     */
    Map<String, Object> recover(Identity.Actor actor, String effectId, RefundTransactions.Audit audit) {
        if (actor.role() != Identity.Role.ADMIN && !actor.transaction()) {
            throw ApiError.denied();
        }
        var inspection = inspectEffect(actor, effectId);
        String state = s(inspection, "current_state");
        String classification = s(inspection, "recovery_classification");
        LOG.info("transaction.recover effect={} state={} classification={}", effectId, state, classification);

        Map<String, Object> result = new LinkedHashMap<>();
        result.put("inspection", inspection);

        if (TransactionStateMachine.LOCAL_FINALIZATION_ELIGIBLE_STATES.contains(state)) {
            var finalized = transactions.finalizeLocalWithFallback(actor, effectId, audit, true);
            result.put("recovery_action", "FINALIZE_LOCAL");
            result.put("effect", finalized);
            return result;
        }
        if ("EXECUTING".equals(state)) {
            var marked = transactions.markExecutingUnknown(actor, effectId, "PROCESS_INTERRUPTED_DURING_EXECUTION", audit);
            result.put("recovery_action", "MARKED_UNKNOWN_FOR_RECONCILIATION");
            result.put("effect", marked);
            return result;
        }
        if ("COMMITTED".equals(state)) {
            result.put("recovery_action", "NONE_ALREADY_COMMITTED");
            result.put("effect", transactions.effect(actor, effectId));
            return result;
        }
        result.put("recovery_action", "REQUIRES_MANUAL_OR_P3_2_RECONCILIATION");
        result.put("effect", transactions.effect(actor, effectId));
        return result;
    }
}
