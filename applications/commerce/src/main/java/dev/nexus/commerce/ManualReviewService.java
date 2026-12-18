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
 * Human Handoff & Manual Review Case management (P3.2.13).
 * Creates durable manual review cases when safe automated recovery is unavailable.
 * Only trusted ADMIN actors may resolve a manual review case with verified evidence.
 */
@Service
@ConditionalOnProperty(name = "nexus.mode", havingValue = "commerce", matchIfMissing = true)
class ManualReviewService {
    private static final Logger LOG = LoggerFactory.getLogger(ManualReviewService.class);

    private final JdbcTemplate db;
    private final Commerce commerce;
    private final RefundTransactions transactions;
    private final ResourceReservationService reservations;
    private final ReconciliationEvidenceService evidenceService;
    private final ObjectMapper json;
    private final TransactionTemplate tx;

    ManualReviewService(
        JdbcTemplate db,
        Commerce commerce,
        RefundTransactions transactions,
        ResourceReservationService reservations,
        ReconciliationEvidenceService evidenceService,
        ObjectMapper json,
        PlatformTransactionManager manager
    ) {
        this.db = db;
        this.commerce = commerce;
        this.transactions = transactions;
        this.reservations = reservations;
        this.evidenceService = evidenceService;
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

    /**
     * Idempotently create or return an OPEN manual review case for an effect.
     * Also marks the effect MANUAL_REVIEW_REQUIRED (preserving reservation!).
     */
    Map<String, Object> openOrGet(
        String tenant,
        Map<String, Object> effectRow,
        ProviderCapabilities.Contract capabilities,
        String reasonCode,
        String certaintyOverride,
        RefundTransactions.Audit audit
    ) {
        String effectId = s(effectRow, "id");
        String intentId = s(effectRow, "intent_id");

        var existing = db.queryForList(
            "SELECT * FROM manual_review_cases WHERE tenant=? AND effect_id=? AND review_status='OPEN'",
            tenant, effectId
        );
        if (!existing.isEmpty()) {
            return format(existing.getFirst());
        }

        var caseRows = db.queryForList("""
            SELECT c.id FROM after_sales_cases c
            JOIN business_intents i ON i.tenant=c.tenant AND i.proposal_id=c.proposal_id
            WHERE c.tenant=? AND i.id=? LIMIT 1
            """, tenant, intentId);
        String caseId = caseRows.isEmpty() ? null : s(caseRows.getFirst(), "id");

        List<String> attemptRefs = db.queryForList(
            "SELECT attempt_id FROM execution_attempts WHERE tenant=? AND effect_id=? ORDER BY attempt_number ASC",
            tenant, effectId
        ).stream().map(r -> s(r, "attempt_id")).toList();

        List<String> evidenceRefs = evidenceService.listByEffect(tenant, effectId)
            .stream().map(r -> s(r, "evidence_id")).toList();

        var res = reservations.findByEffect(tenant, effectId);
        String reservationState = res == null ? "NONE" : s(res, "status");
        reservations.holdForReconciliation(tenant, effectId);

        String reviewId = "mrev-" + UUID.randomUUID();
        db.update("""
            INSERT INTO manual_review_cases(
                tenant, review_id, case_id, intent_id, effect_id, reason_code,
                provider_capabilities, execution_attempt_refs, evidence_refs,
                reservation_state, review_status
            ) VALUES (?, ?, ?, ?, ?, ?, CAST(? AS jsonb), CAST(? AS jsonb), CAST(? AS jsonb), ?, 'OPEN')
            """,
            tenant, reviewId, caseId, intentId, effectId, reasonCode,
            encode(capabilities.toMap()), encode(attemptRefs), encode(evidenceRefs),
            reservationState);

        String certainty = certaintyOverride != null ? certaintyOverride : s(effectRow, "certainty");
        if (!Set.of("UNKNOWN", "NOT_FOUND", "PROVIDER_PENDING", "CONFLICT").contains(certainty)) {
            certainty = "UNKNOWN";
        }
        db.update("""
            UPDATE transaction_effects
            SET status='MANUAL_REVIEW_REQUIRED',
                certainty=?,
                manual_review_id=?,
                error_code=?,
                version=version+1,
                updated_at=now()
            WHERE tenant=? AND id=? AND status IN ('EXECUTING','UNKNOWN','RECONCILIATION_REQUIRED','MANUAL_REVIEW_REQUIRED')
            """, certainty, reviewId, reasonCode, tenant, effectId);

        db.update("""
            UPDATE business_intents SET status='UNRESOLVED', updated_at=now()
            WHERE tenant=? AND id=? AND status IN ('EXECUTING','UNRESOLVED')
            """, tenant, intentId);

        transactions.recordEvent(tenant, effectId, "MANUAL_REVIEW_REQUIRED", reasonCode, audit,
            null, null, null, res == null ? null : s(res, "reservation_id"), certainty, "REQUEST_HUMAN_REVIEW");
        LOG.info("transaction.recovery.manual_handoff effect={} review={} reason={}", effectId, reviewId, reasonCode);

        return format(db.queryForMap(
            "SELECT * FROM manual_review_cases WHERE tenant=? AND review_id=?", tenant, reviewId
        ));
    }

    Map<String, Object> get(Identity.Actor actor, String reviewId) {
        var row = commerce.one(
            "MANUAL_REVIEW_NOT_FOUND",
            "SELECT * FROM manual_review_cases WHERE tenant=? AND review_id=?",
            actor.tenant(), reviewId
        );
        var effectRow = commerce.one(
            "EFFECT_NOT_FOUND",
            "SELECT order_id FROM transaction_effects WHERE tenant=? AND id=?",
            actor.tenant(), s(row, "effect_id")
        );
        commerce.order(actor, s(effectRow, "order_id"));
        return format(row);
    }

    Map<String, Object> findByEffect(Identity.Actor actor, String effectId) {
        var effectRow = commerce.one(
            "EFFECT_NOT_FOUND",
            "SELECT order_id FROM transaction_effects WHERE tenant=? AND id=?",
            actor.tenant(), effectId
        );
        commerce.order(actor, s(effectRow, "order_id"));
        var rows = db.queryForList(
            "SELECT * FROM manual_review_cases WHERE tenant=? AND effect_id=? ORDER BY created_at DESC LIMIT 1",
            actor.tenant(), effectId
        );
        return rows.isEmpty() ? null : format(rows.getFirst());
    }

    /**
     * Admin-only verified resolution of an OPEN manual review case.
     * - outcome='CONFIRMED' requires a valid external_refund_id -> validates evidence & runs idempotent Local Finalization.
     * - outcome='NO_EFFECT' marks NO_EFFECT_CONFIRMED and releases reservation.
     */
    Map<String, Object> resolve(
        Identity.Actor actor,
        String reviewId,
        String outcome,
        String externalRefundId,
        String note,
        RefundTransactions.Audit audit
    ) {
        Identity.requireRole(actor, Identity.Role.ADMIN);
        if (!Set.of("CONFIRMED", "NO_EFFECT").contains(outcome)) {
            throw ApiError.bad("INVALID_REVIEW_OUTCOME");
        }
        String effectId = tx.execute(status -> {
            var review = commerce.one(
                "MANUAL_REVIEW_NOT_FOUND",
                "SELECT * FROM manual_review_cases WHERE tenant=? AND review_id=? FOR UPDATE",
                actor.tenant(), reviewId
            );
            if (!"OPEN".equals(review.get("review_status"))) {
                throw ApiError.conflict("MANUAL_REVIEW_ALREADY_RESOLVED");
            }
            String effId = s(review, "effect_id");
            var effectRow = commerce.one(
                "EFFECT_NOT_FOUND",
                "SELECT * FROM transaction_effects WHERE tenant=? AND id=? FOR UPDATE",
                actor.tenant(), effId
            );
            transactions.lockOrder(actor, s(effectRow, "order_id"));
            var intentRow = transactions.getIntent(actor, s(effectRow, "intent_id"));

            if ("CONFIRMED".equals(outcome)) {
                if (externalRefundId == null || !externalRefundId.matches("[0-9a-f-]{36}")) {
                    throw ApiError.bad("EXTERNAL_REFUND_ID_REQUIRED");
                }
                evidenceService.validateAndPersistRecord(
                    actor.tenant(), effId, s(effectRow, "provider"), s(effectRow, "provider_account_ref"),
                    "MANUAL_VERIFICATION", "admin:" + actor.id(), s(effectRow, "request_fingerprint"),
                    s(effectRow, "merchant_reference"), s(intentRow, "payment_id"),
                    ((Number) effectRow.get("amount_minor")).longValue(), s(effectRow, "currency"),
                    actor.tenant(), s(intentRow, "payment_id"), s(effectRow, "merchant_reference"),
                    externalRefundId, ((Number) effectRow.get("amount_minor")).longValue(),
                    s(effectRow, "currency"), "COMPLETED", null
                );
                db.update("""
                    UPDATE transaction_effects
                    SET status='EXTERNAL_CONFIRMED', certainty='EFFECT_CONFIRMED',
                        external_refund_id=?, response_evidence_ref=?, local_finalization_state='PENDING',
                        error_code=NULL, version=version+1, updated_at=now()
                    WHERE tenant=? AND id=?
                    """, externalRefundId, "manual-review:" + reviewId, actor.tenant(), effId);
                db.update("""
                    UPDATE manual_review_cases
                    SET review_status='RESOLVED_CONFIRMED', resolution_note=?, resolved_by=?, resolved_at=now()
                    WHERE tenant=? AND review_id=?
                    """, note, actor.id(), actor.tenant(), reviewId);
            } else {
                db.update("""
                    UPDATE transaction_effects
                    SET status='NO_EFFECT_CONFIRMED', certainty='NO_EFFECT_CONFIRMED',
                        local_finalization_state='COMPLETED', error_code='MANUAL_NO_EFFECT_CONFIRMED',
                        version=version+1, updated_at=now()
                    WHERE tenant=? AND id=?
                    """, actor.tenant(), effId);
                reservations.release(actor.tenant(), effId);
                db.update("UPDATE business_intents SET status='FAILED', updated_at=now() WHERE tenant=? AND id=?",
                    actor.tenant(), s(effectRow, "intent_id"));
                db.update("""
                    UPDATE manual_review_cases
                    SET review_status='RESOLVED_NO_EFFECT', resolution_note=?, resolved_by=?, resolved_at=now()
                    WHERE tenant=? AND review_id=?
                    """, note, actor.id(), actor.tenant(), reviewId);
                transactions.recordEvent(actor.tenant(), effId, "NO_EFFECT_CONFIRMED", "MANUAL_NO_EFFECT_CONFIRMED",
                    audit, null, null, null, null, "NO_EFFECT_CONFIRMED", "MANUAL_RESOLVE_NO_EFFECT");
            }
            return effId;
        });

        Map<String, Object> effectView = "CONFIRMED".equals(outcome)
            ? transactions.finalizeLocalWithFallback(actor, effectId, audit, true)
            : transactions.effect(actor, effectId);
        return Map.of("review", get(actor, reviewId), "effect", effectView);
    }

    private Map<String, Object> format(Map<String, Object> row) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("review_id", row.get("review_id"));
        out.put("case_id", row.get("case_id"));
        out.put("intent_id", row.get("intent_id"));
        out.put("effect_id", row.get("effect_id"));
        out.put("reason_code", row.get("reason_code"));
        out.put("reservation_state", row.get("reservation_state"));
        out.put("assigned_actor", row.get("assigned_actor"));
        out.put("review_status", row.get("review_status"));
        out.put("resolution_note", row.get("resolution_note"));
        out.put("resolved_by", row.get("resolved_by"));
        out.put("created_at", row.get("created_at"));
        out.put("resolved_at", row.get("resolved_at"));
        return out;
    }
}
