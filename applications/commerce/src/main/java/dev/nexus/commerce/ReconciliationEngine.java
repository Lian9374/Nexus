package dev.nexus.commerce;

import java.sql.Timestamp;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.atomic.AtomicBoolean;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * Capability-aware Reconciliation & Autonomous Recovery Engine (P3.2.03 / P3.2.08 / P3.2.16).
 * Coordinates provider lookups, immutable evidence validation, deterministic policy evaluation,
 * safe idempotent retry, local finalization, and human handoff.
 */
@Service
@ConditionalOnProperty(name = "nexus.mode", havingValue = "commerce", matchIfMissing = true)
class ReconciliationEngine {
    private static final Logger LOG = LoggerFactory.getLogger(ReconciliationEngine.class);

    private final JdbcTemplate db;
    private final Commerce commerce;
    private final RefundTransactions transactions;
    private final SandboxRefundClient sandbox;
    private final ProviderCapabilities providerCapabilities;
    private final ReconciliationEvidenceService evidenceService;
    private final RecoveryPolicyEngine policyEngine;
    private final ManualReviewService manualReview;
    private final TransactionTemplate tx;

    private final AtomicBoolean stopSwitch = new AtomicBoolean(false);
    private final int maxReconciliationAttempts;
    private final int maxWriteAttempts;
    private final int maxProviderCalls;
    private final long initialBackoffMs;
    private final long maxBackoffMs;

    ReconciliationEngine(
        JdbcTemplate db,
        Commerce commerce,
        RefundTransactions transactions,
        SandboxRefundClient sandbox,
        ProviderCapabilities providerCapabilities,
        ReconciliationEvidenceService evidenceService,
        RecoveryPolicyEngine policyEngine,
        ManualReviewService manualReview,
        PlatformTransactionManager manager,
        @Value("${NEXUS_RECOVERY_MAX_ATTEMPTS:5}") int maxReconciliationAttempts,
        @Value("${NEXUS_RECOVERY_MAX_WRITES:2}") int maxWriteAttempts,
        @Value("${NEXUS_RECOVERY_MAX_PROVIDER_CALLS:10}") int maxProviderCalls,
        @Value("${NEXUS_RECOVERY_INITIAL_BACKOFF_MS:500}") long initialBackoffMs,
        @Value("${NEXUS_RECOVERY_MAX_BACKOFF_MS:8000}") long maxBackoffMs
    ) {
        this.db = db;
        this.commerce = commerce;
        this.transactions = transactions;
        this.sandbox = sandbox;
        this.providerCapabilities = providerCapabilities;
        this.evidenceService = evidenceService;
        this.policyEngine = policyEngine;
        this.manualReview = manualReview;
        this.tx = new TransactionTemplate(manager);
        this.maxReconciliationAttempts = maxReconciliationAttempts;
        this.maxWriteAttempts = maxWriteAttempts;
        this.maxProviderCalls = maxProviderCalls;
        this.initialBackoffMs = initialBackoffMs;
        this.maxBackoffMs = maxBackoffMs;
    }

    boolean isStopSwitchActive() { return stopSwitch.get(); }
    boolean setStopSwitch(boolean stopped) {
        stopSwitch.set(stopped);
        LOG.info("transaction.recovery.stop_switch active={}", stopped);
        return stopped;
    }

    private static String s(Map<String, Object> row, String key) {
        return Objects.toString(row.get(key), "");
    }

    private static long n(Map<String, Object> row, String key) {
        return ((Number) row.get(key)).longValue();
    }

    private static Instant ts(Map<String, Object> row, String key) {
        Object val = row.get(key);
        return val instanceof Timestamp t ? t.toInstant() : null;
    }

    /**
     * Execute one controlled, capability-aware reconciliation & recovery cycle for an effect.
     */
    Map<String, Object> reconcile(Identity.Actor actor, String effectId, RefundTransactions.Audit audit) {
        long startNs = System.nanoTime();
        var effectRow = commerce.one(
            "EFFECT_NOT_FOUND",
            "SELECT * FROM transaction_effects WHERE tenant=? AND id=?",
            actor.tenant(), effectId
        );
        commerce.order(actor, s(effectRow, "order_id"));
        var intentRow = transactions.getIntent(actor, s(effectRow, "intent_id"));

        String state = s(effectRow, "status");
        if ("COMMITTED".equals(state)) {
            return buildResponse(actor, effectId, "MARK_COMMITTED", "ALREADY_COMMITTED", "COMPLETED",
                false, List.of(), null, null);
        }
        if ("EXECUTING".equals(state)) {
            // Conservatively mark indeterminate EXECUTING as UNKNOWN before reconciling
            transactions.markExecutingUnknown(actor, effectId, "RECONCILIATION_INSPECTED_EXECUTING", audit);
            effectRow = commerce.one("EFFECT_NOT_FOUND",
                "SELECT * FROM transaction_effects WHERE tenant=? AND id=?", actor.tenant(), effectId);
        }

        // Fast-path: already externally confirmed -> idempotent Local Finalization only
        if (TransactionStateMachine.LOCAL_FINALIZATION_ELIGIBLE_STATES.contains(s(effectRow, "status"))) {
            transactions.finalizeLocalWithFallback(actor, effectId, audit, true);
            completeActiveJob(actor.tenant(), effectId, "FINALIZE_LOCAL_STATE", "COMPLETED");
            return buildResponse(actor, effectId, "FINALIZE_LOCAL_STATE", "EXTERNAL_EFFECT_CONFIRMED",
                "COMPLETED", false, List.of(), null, null);
        }

        ProviderCapabilities.Contract caps = providerCapabilities.resolveOrOpaque(
            s(effectRow, "provider"), s(effectRow, "operation_type"), s(effectRow, "provider_account_ref")
        );

        // Evaluate initial policy (may decide QUERY_PROVIDER, RETRY_WITH_EXISTING_KEY, REQUEST_HUMAN_REVIEW, etc.)
        RecoveryPolicyEngine.Decision decision = evaluatePolicy(actor.tenant(), effectRow, intentRow, caps, null);
        List<String> collectedEvidence = new ArrayList<>();
        ReconciliationEvidenceService.ValidatedEvidence freshEvidence = null;

        // If policy says QUERY_PROVIDER (or WAIT_AND_QUERY on explicit reconcile trigger), perform lookup
        if (decision.action() == RecoveryPolicyEngine.Action.QUERY_PROVIDER
                || decision.action() == RecoveryPolicyEngine.Action.WAIT_AND_QUERY) {
            if (caps.supports_lookup_by_reference() || caps.supports_lookup_by_idempotency_key()) {
                SandboxRefundClient.LookupResult lookup = caps.supports_lookup_by_reference()
                    ? sandbox.lookupByMerchantReference(s(effectRow, "merchant_reference"))
                    : sandbox.lookupByIdempotencyKey(s(effectRow, "idempotency_key"));

                String sourceRef = caps.supports_lookup_by_reference()
                    ? "merchant_reference:" + s(effectRow, "merchant_reference")
                    : "idempotency_key:" + s(effectRow, "idempotency_key");

                final var finalEffectRow = effectRow;
                freshEvidence = tx.execute(st -> {
                    db.update("""
                        UPDATE transaction_effects
                        SET reconciliation_attempts = reconciliation_attempts + 1,
                            provider_calls = provider_calls + 1,
                            recovery_started_at = COALESCE(recovery_started_at, now()),
                            updated_at = now()
                        WHERE tenant=? AND id=?
                        """, actor.tenant(), effectId);
                    return evidenceService.recordLookup(actor.tenant(), finalEffectRow, intentRow, lookup, sourceRef);
                });
                if (freshEvidence != null) {
                    collectedEvidence.add(freshEvidence.evidenceId());
                }
                effectRow = commerce.one("EFFECT_NOT_FOUND",
                    "SELECT * FROM transaction_effects WHERE tenant=? AND id=?", actor.tenant(), effectId);
                decision = evaluatePolicy(actor.tenant(), effectRow, intentRow, caps, freshEvidence);
            }
        } else if (decision.action() != RecoveryPolicyEngine.Action.MARK_COMMITTED
                && decision.action() != RecoveryPolicyEngine.Action.MARK_NO_EFFECT) {
            db.update("""
                UPDATE transaction_effects
                SET reconciliation_attempts = reconciliation_attempts + 1,
                    recovery_started_at = COALESCE(recovery_started_at, now()),
                    updated_at = now()
                WHERE tenant=? AND id=?
                """, actor.tenant(), effectId);
            effectRow = commerce.one("EFFECT_NOT_FOUND",
                "SELECT * FROM transaction_effects WHERE tenant=? AND id=?", actor.tenant(), effectId);
        }

        // Execute the deterministic RecoveryDecision
        boolean externalWriteRepeated = false;
        String recoveryStatus;
        Map<String, Object> reviewObj = null;
        String jobId = null;

        switch (decision.action()) {
            case FINALIZE_LOCAL_STATE -> {
                String extId = freshEvidence != null && freshEvidence.externalTransactionId() != null
                    ? freshEvidence.externalTransactionId()
                    : findConfirmedExternalId(actor.tenant(), effectRow);
                String evRef = collectedEvidence.isEmpty() ? "reconciled-evidence" : collectedEvidence.getLast();
                transactions.confirmFromEvidenceAndFinalize(actor, effectId, extId, evRef, audit);
                completeActiveJob(actor.tenant(), effectId, decision.action().name(), "COMPLETED");
                recoveryStatus = "COMPLETED";
            }
            case RETRY_WITH_EXISTING_KEY -> {
                externalWriteRepeated = true;
                Map<String, Object> retried = transactions.safeRetry(actor, effectId, audit);
                String postStatus = Objects.toString(retried.get("status"));
                if ("COMMITTED".equals(postStatus)) {
                    completeActiveJob(actor.tenant(), effectId, decision.action().name(), "COMPLETED");
                    recoveryStatus = "COMPLETED";
                } else if ("IDEMPOTENCY_KEY_EXPIRED".equals(retried.get("error_code"))) {
                    var latest = commerce.one("EFFECT_NOT_FOUND",
                        "SELECT * FROM transaction_effects WHERE tenant=? AND id=?", actor.tenant(), effectId);
                    reviewObj = tx.execute(st -> manualReview.openOrGet(
                        actor.tenant(), latest, caps, "IDEMPOTENCY_KEY_EXPIRED", "UNKNOWN", audit));
                    completeActiveJob(actor.tenant(), effectId, "REQUEST_HUMAN_REVIEW", "MANUAL_REVIEW");
                    recoveryStatus = "MANUAL_REVIEW";
                } else {
                    jobId = scheduleOrUpdateJob(actor.tenant(), effectId, "RECONCILE",
                        decision.nextAttemptAt() != null ? decision.nextAttemptAt() : Instant.now().plusMillis(initialBackoffMs),
                        decision.action().name(), Objects.toString(retried.get("error_code"), null), true);
                    recoveryStatus = "WAITING_RETRY";
                }
            }
            case WAIT_AND_QUERY -> {
                String certainty = freshEvidence != null ? freshEvidence.certaintyClassification() : "UNKNOWN";
                if (Set.of("NOT_FOUND", "PROVIDER_PENDING", "UNKNOWN").contains(certainty)) {
                    db.update("""
                        UPDATE transaction_effects
                        SET status='RECONCILIATION_REQUIRED', certainty=?, version=version+1, updated_at=now()
                        WHERE tenant=? AND id=? AND status IN ('UNKNOWN','RECONCILIATION_REQUIRED')
                        """, certainty, actor.tenant(), effectId);
                }
                Instant nextAt = decision.nextAttemptAt() != null
                    ? decision.nextAttemptAt() : Instant.now().plusMillis(initialBackoffMs);
                jobId = scheduleOrUpdateJob(actor.tenant(), effectId, "RECONCILE", nextAt,
                    decision.action().name(), decision.reasonCode(), false);
                recoveryStatus = "WAITING_RETRY";
            }
            case REQUEST_HUMAN_REVIEW -> {
                final var latestEffect = effectRow;
                final var finalDecision = decision;
                final var finalFresh = freshEvidence;
                reviewObj = tx.execute(st -> manualReview.openOrGet(
                    actor.tenant(),
                    latestEffect,
                    caps,
                    finalDecision.manualReviewReason() != null ? finalDecision.manualReviewReason() : finalDecision.reasonCode(),
                    finalFresh != null ? finalFresh.certaintyClassification() : null,
                    audit
                ));
                completeActiveJob(actor.tenant(), effectId, decision.action().name(), "MANUAL_REVIEW");
                recoveryStatus = "MANUAL_REVIEW";
            }
            case STOP_RECOVERY -> {
                jobId = scheduleOrUpdateJob(actor.tenant(), effectId, "RECONCILE",
                    Instant.now().plusMillis(maxBackoffMs), decision.action().name(), decision.reasonCode(), false);
                recoveryStatus = "STOPPED";
            }
            default -> {
                completeActiveJob(actor.tenant(), effectId, decision.action().name(), "COMPLETED");
                recoveryStatus = "COMPLETED";
            }
        }

        long durationMs = (System.nanoTime() - startNs) / 1_000_000;
        LOG.info("transaction.recovery.complete effect={} decision={} reason={} status={} duration_ms={}",
            effectId, decision.action(), decision.reasonCode(), recoveryStatus, durationMs);

        return buildResponse(actor, effectId, decision.action().name(), decision.reasonCode(),
            recoveryStatus, externalWriteRepeated, collectedEvidence, reviewObj, jobId);
    }

    /**
     * P3.2.16 Trusted Webhook Ingress: validates evidence, deduplicates by event_id,
     * never overwrites already committed terminal state, and triggers idempotent Local Finalization
     * if verified COMPLETED.
     */
    Map<String, Object> handleWebhook(
        Identity.Actor actor,
        String providerId,
        String eventId,
        String paymentId,
        String merchantReference,
        String externalRefundId,
        long amountMinor,
        String currency,
        String providerStatus,
        RefundTransactions.Audit audit
    ) {
        var effects = db.queryForList(
            "SELECT * FROM transaction_effects WHERE tenant=? AND provider=? AND merchant_reference=?",
            actor.tenant(), providerId, merchantReference
        );
        if (effects.isEmpty()) {
            throw ApiError.missing("EFFECT_NOT_FOUND");
        }
        var effectRow = effects.getFirst();
        String effectId = s(effectRow, "id");
        var intentRow = transactions.getIntent(actor, s(effectRow, "intent_id"));

        var validated = tx.execute(st -> evidenceService.validateAndPersistRecord(
            actor.tenant(), effectId, providerId, s(effectRow, "provider_account_ref"),
            "WEBHOOK", "webhook:" + eventId, s(effectRow, "request_fingerprint"),
            s(effectRow, "merchant_reference"), s(intentRow, "payment_id"),
            n(effectRow, "amount_minor"), s(effectRow, "currency"),
            actor.tenant(), paymentId, merchantReference, externalRefundId,
            amountMinor, currency, providerStatus, eventId
        ));

        // Late webhook must NEVER overwrite already committed terminal state!
        String currentState = s(effectRow, "status");
        if ("COMMITTED".equals(currentState)) {
            return Map.of(
                "accepted", true,
                "effect_id", effectId,
                "evidence_id", validated.evidenceId(),
                "status", "COMMITTED",
                "late_event_ignored", true
            );
        }
        if ("EFFECT_CONFIRMED".equals(validated.certaintyClassification())) {
            var finalized = transactions.confirmFromEvidenceAndFinalize(
                actor, effectId, validated.externalTransactionId(), validated.evidenceId(), audit);
            completeActiveJob(actor.tenant(), effectId, "WEBHOOK_FINALIZE", "COMPLETED");
            return Map.of(
                "accepted", true,
                "effect_id", effectId,
                "evidence_id", validated.evidenceId(),
                "effect", finalized
            );
        }
        if ("CONFLICT".equals(validated.certaintyClassification())) {
            ProviderCapabilities.Contract caps = providerCapabilities.resolveOrOpaque(
                providerId, s(effectRow, "operation_type"), s(effectRow, "provider_account_ref"));
            var review = tx.execute(st -> manualReview.openOrGet(
                actor.tenant(), effectRow, caps, validated.conflictReason(), "CONFLICT", audit));
            completeActiveJob(actor.tenant(), effectId, "WEBHOOK_CONFLICT", "MANUAL_REVIEW");
            return Map.of(
                "accepted", true,
                "effect_id", effectId,
                "evidence_id", validated.evidenceId(),
                "manual_review", review
            );
        }
        return Map.of(
            "accepted", true,
            "effect_id", effectId,
            "evidence_id", validated.evidenceId(),
            "certainty", validated.certaintyClassification()
        );
    }

    Map<String, Object> recoveryStatus(Identity.Actor actor, String effectId) {
        var effectView = transactions.effect(actor, effectId);
        var evidence = evidenceService.listByEffect(actor.tenant(), effectId);
        var jobs = db.queryForList(
            "SELECT * FROM recovery_jobs WHERE tenant=? AND effect_id=? ORDER BY created_at DESC LIMIT 5",
            actor.tenant(), effectId
        );
        var review = manualReview.findByEffect(actor, effectId);
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("effect", effectView);
        out.put("evidence_count", evidence.size());
        out.put("evidence", evidence);
        out.put("recovery_jobs", jobs);
        out.put("manual_review", review);
        out.put("stop_switch_active", stopSwitch.get());
        return out;
    }

    String enqueueJobIfMissing(String tenant, String effectId, String jobType) {
        return scheduleOrUpdateJob(tenant, effectId, jobType, Instant.now(), "ENQUEUED", null, false);
    }

    private String scheduleOrUpdateJob(
        String tenant, String effectId, String jobType, Instant nextAt,
        String decision, String error, boolean incrementWrite
    ) {
        return tx.execute(st -> {
            var active = db.queryForList("""
                SELECT job_id FROM recovery_jobs
                WHERE tenant=? AND effect_id=? AND status IN ('PENDING','CLAIMED','RUNNING','WAITING_RETRY')
                FOR UPDATE
                """, tenant, effectId);
            if (!active.isEmpty()) {
                String existingId = s(active.getFirst(), "job_id");
                db.update("""
                    UPDATE recovery_jobs
                    SET status='WAITING_RETRY',
                        attempt_count = attempt_count + 1,
                        write_attempt_count = write_attempt_count + ?,
                        next_execution_at = ?,
                        last_decision = ?,
                        last_error = ?,
                        owner_id = NULL,
                        lease_until = NULL,
                        updated_at = now()
                    WHERE tenant=? AND job_id=?
                    """, incrementWrite ? 1 : 0, Timestamp.from(nextAt), decision, error, tenant, existingId);
                return existingId;
            }
            String jobId = "rjob-" + UUID.randomUUID();
            db.update("""
                INSERT INTO recovery_jobs(
                    tenant, job_id, effect_id, job_type, status, attempt_count, write_attempt_count,
                    max_reconciliation_attempts, max_write_attempts, max_provider_calls,
                    next_execution_at, policy_version, last_decision, last_error
                ) VALUES (?, ?, ?, ?, 'WAITING_RETRY', 1, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                tenant, jobId, effectId, jobType, incrementWrite ? 1 : 0,
                maxReconciliationAttempts, maxWriteAttempts, maxProviderCalls,
                Timestamp.from(nextAt), RecoveryPolicyEngine.POLICY_VERSION, decision, error);
            return jobId;
        });
    }

    private void completeActiveJob(String tenant, String effectId, String decision, String terminalStatus) {
        tx.executeWithoutResult(st -> db.update("""
            UPDATE recovery_jobs
            SET status=?, last_decision=?, owner_id=NULL, lease_until=NULL, updated_at=now()
            WHERE tenant=? AND effect_id=? AND status IN ('PENDING','CLAIMED','RUNNING','WAITING_RETRY')
            """, terminalStatus, decision, tenant, effectId));
    }

    private RecoveryPolicyEngine.Decision evaluatePolicy(
        String tenant,
        Map<String, Object> effectRow,
        Map<String, Object> intentRow,
        ProviderCapabilities.Contract caps,
        ReconciliationEvidenceService.ValidatedEvidence freshEvidence
    ) {
        String effectId = s(effectRow, "id");
        Map<String, Object> latestEvRow = freshEvidence == null ? evidenceService.latestByEffect(tenant, effectId) : null;
        String evId = freshEvidence != null ? freshEvidence.evidenceId()
            : (latestEvRow == null ? null : s(latestEvRow, "evidence_id"));
        String evCert = freshEvidence != null ? freshEvidence.certaintyClassification()
            : (latestEvRow == null ? null : s(latestEvRow, "certainty_classification"));
        String evConflict = freshEvidence != null ? freshEvidence.conflictReason()
            : (latestEvRow == null || latestEvRow.get("conflict_reason") == null ? null : s(latestEvRow, "conflict_reason"));

        var attempts = db.queryForList(
            "SELECT started_at FROM execution_attempts WHERE tenant=? AND effect_id=? ORDER BY attempt_number DESC LIMIT 1",
            tenant, effectId
        );
        Instant lastAttemptAt = attempts.isEmpty() ? ts(effectRow, "created_at") : ts(attempts.getFirst(), "started_at");
        String authErr = transactions.checkWriteAuthorizationError(tenant, intentRow);

        int reconAttempts = (int) n(effectRow, "reconciliation_attempts");
        int writeAttempts = (int) n(effectRow, "attempt_count");
        int providerCalls = (int) n(effectRow, "provider_calls");
        Instant startedAt = ts(effectRow, "recovery_started_at");
        Instant deadline = startedAt == null ? Instant.now().plusSeconds(900) : startedAt.plusSeconds(900);

        RecoveryPolicyEngine.Budget budget = new RecoveryPolicyEngine.Budget(
            reconAttempts, maxReconciliationAttempts,
            writeAttempts, maxWriteAttempts,
            providerCalls, maxProviderCalls,
            deadline, initialBackoffMs, maxBackoffMs
        );

        return policyEngine.evaluate(new RecoveryPolicyEngine.Input(
            s(effectRow, "status"),
            s(effectRow, "local_finalization_state"),
            s(effectRow, "capability_version"),
            ts(effectRow, "created_at"),
            lastAttemptAt,
            caps,
            evId,
            evCert,
            evConflict,
            authErr == null,
            authErr,
            stopSwitch.get(),
            budget,
            Instant.now()
        ));
    }

    private String findConfirmedExternalId(String tenant, Map<String, Object> effectRow) {
        if (effectRow.get("external_refund_id") != null) {
            return s(effectRow, "external_refund_id");
        }
        var rows = db.queryForList("""
            SELECT external_transaction_id FROM reconciliation_evidence
            WHERE tenant=? AND effect_id=? AND certainty_classification='EFFECT_CONFIRMED'
              AND external_transaction_id IS NOT NULL
            ORDER BY observed_at DESC LIMIT 1
            """, tenant, s(effectRow, "id"));
        if (rows.isEmpty()) throw ApiError.conflict("EXTERNAL_EVIDENCE_MISSING");
        return s(rows.getFirst(), "external_transaction_id");
    }

    private Map<String, Object> buildResponse(
        Identity.Actor actor,
        String effectId,
        String action,
        String reasonCode,
        String recoveryStatus,
        boolean externalWriteRepeated,
        List<String> evidenceRefs,
        Map<String, Object> manualReviewObj,
        String jobId
    ) {
        var effectView = transactions.effect(actor, effectId);
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("effect_id", effectId);
        out.put("external_effect_certainty", effectView.get("external_effect_certainty"));
        out.put("recovery_action", action);
        out.put("reason_code", reasonCode);
        out.put("policy_version", RecoveryPolicyEngine.POLICY_VERSION);
        out.put("recovery_status", recoveryStatus);
        out.put("business_status", effectView.get("status"));
        out.put("external_refund_id", effectView.get("external_refund_id"));
        out.put("evidence_refs", evidenceRefs);
        out.put("external_write_repeated", externalWriteRepeated);
        if (manualReviewObj != null) out.put("manual_review", manualReviewObj);
        if (jobId != null) out.put("recovery_job_id", jobId);
        out.put("effect", effectView);
        return out;
    }
}
