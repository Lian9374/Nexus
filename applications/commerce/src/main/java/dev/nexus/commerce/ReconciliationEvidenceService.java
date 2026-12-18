package dev.nexus.commerce;

import java.util.*;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

/**
 * Immutable external reconciliation evidence persistence and strict 8-point validator (P3.2.04 / P3.2.05).
 * Late evidence never overwrites already committed terminal state.
 * Mismatched fields produce CONFLICT / EVIDENCE_CONFLICT and halt automatic writes.
 */
@Service
@ConditionalOnProperty(name = "nexus.mode", havingValue = "commerce", matchIfMissing = true)
class ReconciliationEvidenceService {
    record ValidatedEvidence(
        String evidenceId,
        String verificationStatus,
        String certaintyClassification,
        String externalTransactionId,
        String conflictReason
    ) {}

    private final JdbcTemplate db;

    ReconciliationEvidenceService(JdbcTemplate db) {
        this.db = db;
    }

    private static String s(Map<String, Object> row, String key) {
        return Objects.toString(row.get(key), "");
    }

    private static long n(Map<String, Object> row, String key) {
        return ((Number) row.get(key)).longValue();
    }

    ValidatedEvidence recordLookup(
        String tenant,
        Map<String, Object> effectRow,
        Map<String, Object> intentRow,
        SandboxRefundClient.LookupResult lookup,
        String sourceReference
    ) {
        String effectId = s(effectRow, "id");
        String providerId = s(effectRow, "provider");
        String accountRef = s(effectRow, "provider_account_ref");
        String expectedMerchant = s(effectRow, "merchant_reference");
        String expectedPayment = s(intentRow, "payment_id");
        long expectedAmount = n(effectRow, "amount_minor");
        String expectedCurrency = s(effectRow, "currency");
        String reqFingerprint = s(effectRow, "request_fingerprint");

        if (!lookup.available() || !lookup.supported()) {
            return persist(tenant, effectId, providerId, accountRef, "PROVIDER_STATUS_QUERY",
                sourceReference, expectedMerchant, null, reqFingerprint, null, null,
                lookup.errorCode(), "REJECTED", "UNKNOWN", lookup.errorCode(),
                "lookup:" + sourceReference, null);
        }

        List<SandboxRefundClient.LookupRecord> records = lookup.records();
        if (records.isEmpty()) {
            // NOT_FOUND is explicitly distinct from NO_EFFECT_CONFIRMED!
            return persist(tenant, effectId, providerId, accountRef, "PROVIDER_STATUS_QUERY",
                sourceReference, expectedMerchant, null, reqFingerprint, null, null,
                "NOT_FOUND", "NOT_FOUND", "NOT_FOUND", null,
                "lookup:" + sourceReference + ":empty", null);
        }

        if (records.size() > 1) {
            // Multiple records for the same merchant_reference indicate conflict / duplicate side-effect.
            return persist(tenant, effectId, providerId, accountRef, "PROVIDER_STATUS_QUERY",
                sourceReference, expectedMerchant, records.getFirst().id(), reqFingerprint,
                records.getFirst().amountMinor(), records.getFirst().currency(),
                "MULTIPLE_RECORDS", "CONFLICT", "CONFLICT", "EVIDENCE_CONFLICT_MULTIPLE_RECORDS",
                "lookup:" + sourceReference + ":count=" + records.size(), null);
        }

        SandboxRefundClient.LookupRecord rec = records.getFirst();
        return validateAndPersistRecord(
            tenant, effectId, providerId, accountRef, "PROVIDER_STATUS_QUERY",
            sourceReference, reqFingerprint, expectedMerchant, expectedPayment,
            expectedAmount, expectedCurrency, rec.tenant(), rec.paymentId(),
            rec.merchantReference(), rec.id(), rec.amountMinor(), rec.currency(),
            rec.status(), null
        );
    }

    /**
     * Validate and persist a single external record from query, webhook, or manual verification.
     * Enforces provider, account/tenant, merchant_reference, payment_id, amount, currency,
     * operation semantics, and webhook event_id deduplication.
     */
    ValidatedEvidence validateAndPersistRecord(
        String tenant,
        String effectId,
        String providerId,
        String expectedAccountRef,
        String evidenceType,
        String sourceReference,
        String reqFingerprint,
        String expectedMerchant,
        String expectedPayment,
        long expectedAmount,
        String expectedCurrency,
        String observedTenant,
        String observedPayment,
        String observedMerchant,
        String observedExternalId,
        long observedAmount,
        String observedCurrency,
        String observedStatus,
        String eventId
    ) {
        // Deduplicate webhooks by (tenant, provider_id, event_id)
        if (eventId != null && !eventId.isBlank()) {
            var existing = db.queryForList(
                "SELECT evidence_id, verification_status, certainty_classification, external_transaction_id, conflict_reason "
                + "FROM reconciliation_evidence WHERE tenant=? AND provider_id=? AND event_id=?",
                tenant, providerId, eventId
            );
            if (!existing.isEmpty()) {
                var row = existing.getFirst();
                return new ValidatedEvidence(
                    s(row, "evidence_id"),
                    s(row, "verification_status"),
                    s(row, "certainty_classification"),
                    row.get("external_transaction_id") == null ? null : s(row, "external_transaction_id"),
                    row.get("conflict_reason") == null ? null : s(row, "conflict_reason")
                );
            }
        }

        String conflict = null;
        if (!tenant.equals(observedTenant)) {
            conflict = "EVIDENCE_CONFLICT_PROVIDER_ACCOUNT";
        } else if (!expectedMerchant.equals(observedMerchant)) {
            conflict = "EVIDENCE_CONFLICT_MERCHANT_REFERENCE";
        } else if (!expectedPayment.equals(observedPayment)) {
            conflict = "EVIDENCE_CONFLICT_PAYMENT_REFERENCE";
        } else if (expectedAmount != observedAmount) {
            conflict = "EVIDENCE_CONFLICT_AMOUNT";
        } else if (!expectedCurrency.equals(observedCurrency)) {
            conflict = "EVIDENCE_CONFLICT_CURRENCY";
        } else if (observedExternalId == null || !observedExternalId.matches("[0-9a-f-]{36}")) {
            conflict = "EVIDENCE_CONFLICT_EXTERNAL_ID";
        }

        if (conflict != null) {
            return persist(tenant, effectId, providerId, expectedAccountRef, evidenceType,
                sourceReference, observedMerchant, observedExternalId, reqFingerprint,
                observedAmount, observedCurrency, observedStatus, "CONFLICT", "CONFLICT",
                conflict, evidenceType + ":" + sourceReference, eventId);
        }

        if ("COMPLETED".equals(observedStatus)) {
            return persist(tenant, effectId, providerId, expectedAccountRef, evidenceType,
                sourceReference, observedMerchant, observedExternalId, reqFingerprint,
                observedAmount, observedCurrency, observedStatus, "VERIFIED", "EFFECT_CONFIRMED",
                null, evidenceType + ":" + observedExternalId, eventId);
        }
        if ("PENDING".equals(observedStatus)) {
            return persist(tenant, effectId, providerId, expectedAccountRef, evidenceType,
                sourceReference, observedMerchant, observedExternalId, reqFingerprint,
                observedAmount, observedCurrency, observedStatus, "PENDING", "PROVIDER_PENDING",
                null, evidenceType + ":" + observedExternalId + ":pending", eventId);
        }
        return persist(tenant, effectId, providerId, expectedAccountRef, evidenceType,
            sourceReference, observedMerchant, observedExternalId, reqFingerprint,
            observedAmount, observedCurrency, observedStatus, "CONFLICT", "CONFLICT",
            "EVIDENCE_CONFLICT_STATUS", evidenceType + ":" + observedStatus, eventId);
    }

    private ValidatedEvidence persist(
        String tenant,
        String effectId,
        String providerId,
        String accountRef,
        String evidenceType,
        String sourceReference,
        String merchantReference,
        String externalTransactionId,
        String reqFingerprint,
        Long amountMinor,
        String currency,
        String providerStatus,
        String verificationStatus,
        String certaintyClassification,
        String conflictReason,
        String payloadRef,
        String eventId
    ) {
        String evidenceId = "ev-" + UUID.randomUUID();
        try {
            db.update("""
                INSERT INTO reconciliation_evidence(
                    tenant, evidence_id, effect_id, provider_id, provider_account_ref,
                    evidence_type, source_reference, merchant_reference, external_transaction_id,
                    request_fingerprint, amount_minor, currency, provider_status,
                    verification_status, certainty_classification, conflict_reason,
                    evidence_payload_ref, event_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                tenant, evidenceId, effectId, providerId, accountRef,
                evidenceType, sourceReference, merchantReference, externalTransactionId,
                reqFingerprint, amountMinor, currency, providerStatus,
                verificationStatus, certaintyClassification, conflictReason,
                payloadRef, eventId);
        } catch (DuplicateKeyException duplicate) {
            if (eventId != null) {
                var existing = db.queryForList(
                    "SELECT evidence_id, verification_status, certainty_classification, external_transaction_id, conflict_reason "
                    + "FROM reconciliation_evidence WHERE tenant=? AND provider_id=? AND event_id=?",
                    tenant, providerId, eventId
                );
                if (!existing.isEmpty()) {
                    var row = existing.getFirst();
                    return new ValidatedEvidence(
                        s(row, "evidence_id"),
                        s(row, "verification_status"),
                        s(row, "certainty_classification"),
                        row.get("external_transaction_id") == null ? null : s(row, "external_transaction_id"),
                        row.get("conflict_reason") == null ? null : s(row, "conflict_reason")
                    );
                }
            }
            throw duplicate;
        }
        return new ValidatedEvidence(
            evidenceId, verificationStatus, certaintyClassification, externalTransactionId, conflictReason
        );
    }

    List<Map<String, Object>> listByEffect(String tenant, String effectId) {
        return db.queryForList(
            "SELECT * FROM reconciliation_evidence WHERE tenant=? AND effect_id=? ORDER BY observed_at ASC, evidence_id ASC",
            tenant, effectId
        );
    }

    Map<String, Object> latestByEffect(String tenant, String effectId) {
        var rows = db.queryForList(
            "SELECT * FROM reconciliation_evidence WHERE tenant=? AND effect_id=? ORDER BY observed_at DESC LIMIT 1",
            tenant, effectId
        );
        return rows.isEmpty() ? null : rows.getFirst();
    }
}
