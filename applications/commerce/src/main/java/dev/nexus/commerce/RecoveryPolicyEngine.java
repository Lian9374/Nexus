package dev.nexus.commerce;

import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.concurrent.ThreadLocalRandom;
import org.springframework.stereotype.Component;

/**
 * Deterministic, versioned Recovery Policy Engine (P3.2.06 / P3.2.07 / P3.2.09).
 * Evaluates (effect, capabilities, attempts, evidence, authorization, budget)
 * and produces a structured RecoveryDecision. Never driven by LLM prose.
 */
@Component
final class RecoveryPolicyEngine {
    static final String POLICY_VERSION = "recovery-policy-v1";

    enum Action {
        QUERY_PROVIDER,
        WAIT_AND_QUERY,
        RETRY_WITH_EXISTING_KEY,
        FINALIZE_LOCAL_STATE,
        RELEASE_RESERVATION,
        MARK_COMMITTED,
        MARK_NO_EFFECT,
        REQUEST_HUMAN_REVIEW,
        STOP_RECOVERY
    }

    record Budget(
        int reconciliationAttempts,
        int maxReconciliationAttempts,
        int writeAttempts,
        int maxWriteAttempts,
        int providerCalls,
        int maxProviderCalls,
        Instant deadline,
        long initialBackoffMs,
        long maxBackoffMs
    ) {
        boolean exhausted(Instant now) {
            return reconciliationAttempts >= maxReconciliationAttempts
                || providerCalls >= maxProviderCalls
                || (deadline != null && !deadline.isAfter(now));
        }

        Duration nextBackoff(int attemptNumber) {
            long base = Math.max(100L, initialBackoffMs);
            long cap = Math.max(base, maxBackoffMs);
            int shift = Math.min(Math.max(0, attemptNumber - 1), 10);
            long raw = Math.min(cap, base * (1L << shift));
            long jitter = raw <= 200 ? 0L : ThreadLocalRandom.current().nextLong(0, Math.max(1L, raw / 4));
            return Duration.ofMillis(Math.min(cap, raw + jitter));
        }
    }

    record Decision(
        Action action,
        String reasonCode,
        List<String> evidenceRefs,
        String policyVersion,
        boolean allowed,
        Instant nextAttemptAt,
        List<String> requiredConditions,
        String manualReviewReason
    ) {}

    record Input(
        String effectState,
        String localFinalizationState,
        String recordedCapabilityVersion,
        Instant effectCreatedAt,
        Instant lastAttemptStartedAt,
        ProviderCapabilities.Contract capabilities,
        String latestEvidenceId,
        String latestEvidenceCertainty,
        String latestConflictReason,
        boolean authorizationValidForWrite,
        String authorizationErrorCode,
        boolean stopSwitchActive,
        Budget budget,
        Instant now
    ) {}

    Decision evaluate(Input in) {
        List<String> refs = in.latestEvidenceId() == null ? List.of() : List.of(in.latestEvidenceId());

        // Priority 1: Already committed
        if ("COMMITTED".equals(in.effectState()) && "COMPLETED".equals(in.localFinalizationState())) {
            return new Decision(Action.MARK_COMMITTED, "ALREADY_COMMITTED", refs,
                POLICY_VERSION, true, null, List.of(), null);
        }

        // Priority 2: Trusted external success -> Local Finalization (never re-pay!)
        if (TransactionStateMachine.LOCAL_FINALIZATION_ELIGIBLE_STATES.contains(in.effectState())
                || "EFFECT_CONFIRMED".equals(in.latestEvidenceCertainty())) {
            return new Decision(Action.FINALIZE_LOCAL_STATE, "EXTERNAL_EFFECT_CONFIRMED", refs,
                POLICY_VERSION, true, null, List.of("idempotent_local_finalization"), null);
        }

        // Priority 3: Evidence conflict -> halt automatic writes and hand off to human
        if ("CONFLICT".equals(in.latestEvidenceCertainty())) {
            String reason = in.latestConflictReason() != null ? in.latestConflictReason() : "EVIDENCE_CONFLICT";
            return new Decision(Action.REQUEST_HUMAN_REVIEW, reason, refs,
                POLICY_VERSION, false, null, List.of("human_verification"), reason);
        }

        // Priority 4: Already terminal no-effect
        if ("NO_EFFECT_CONFIRMED".equals(in.effectState()) || "FAILED".equals(in.effectState())) {
            return new Decision(Action.MARK_NO_EFFECT, "ALREADY_NO_EFFECT_CONFIRMED", refs,
                POLICY_VERSION, true, null, List.of(), null);
        }

        // Priority 5: Capability version drift or unverified capability -> conservative human review
        ProviderCapabilities.Contract caps = in.capabilities();
        if (caps == null || "unverified-v0".equals(caps.capability_version())) {
            return new Decision(Action.REQUEST_HUMAN_REVIEW, "CAPABILITY_UNCERTAIN", refs,
                POLICY_VERSION, false, null, List.of("trusted_capability_declaration"), "CAPABILITY_UNCERTAIN");
        }
        if (in.recordedCapabilityVersion() != null
                && !in.recordedCapabilityVersion().isBlank()
                && !in.recordedCapabilityVersion().equals(caps.capability_version())) {
            return new Decision(Action.REQUEST_HUMAN_REVIEW, "CAPABILITY_VERSION_CHANGED", refs,
                POLICY_VERSION, false, null, List.of("capability_reassessment"), "CAPABILITY_VERSION_CHANGED");
        }

        // Priority 6: Budget exhausted
        if (in.budget().exhausted(in.now())) {
            return new Decision(Action.REQUEST_HUMAN_REVIEW, "RECOVERY_BUDGET_EXHAUSTED", refs,
                POLICY_VERSION, false, null, List.of("human_verification"), "RECOVERY_BUDGET_EXHAUSTED");
        }

        // Priority 7: Provider pending -> wait and query again
        if ("PROVIDER_PENDING".equals(in.latestEvidenceCertainty())) {
            if (caps.supports_lookup_by_reference() || caps.supports_lookup_by_idempotency_key()) {
                Instant next = in.now().plus(in.budget().nextBackoff(in.budget().reconciliationAttempts() + 1));
                return new Decision(Action.WAIT_AND_QUERY, "PROVIDER_PENDING", refs,
                    POLICY_VERSION, true, next, List.of("provider_query_retry"), null);
            }
            return new Decision(Action.REQUEST_HUMAN_REVIEW, "PROVIDER_PENDING_NO_LOOKUP", refs,
                POLICY_VERSION, false, null, List.of("human_verification"), "PROVIDER_PENDING_NO_LOOKUP");
        }

        boolean supportsQuery = caps.supports_lookup_by_reference() || caps.supports_lookup_by_idempotency_key();
        boolean supportsIdemp = caps.supports_idempotency_key();

        // Level D: Opaque Provider (neither idempotency nor query)
        if (!supportsQuery && !supportsIdemp) {
            return new Decision(Action.REQUEST_HUMAN_REVIEW, "PROVIDER_OPAQUE_NO_SAFE_RECOVERY", refs,
                POLICY_VERSION, false, null, List.of("human_verification"), "PROVIDER_OPAQUE_NO_SAFE_RECOVERY");
        }

        // Level A (Idempotency + Query) & Level C (Query Only): query first if not yet queried or within visibility delay
        if (supportsQuery) {
            if (in.latestEvidenceCertainty() == null) {
                return new Decision(Action.QUERY_PROVIDER, "QUERY_BEFORE_RETRY", refs,
                    POLICY_VERSION, true, in.now(), List.of("provider_status_query"), null);
            }
            if ("NOT_FOUND".equals(in.latestEvidenceCertainty())) {
                if (caps.withinVisibilityDelay(in.lastAttemptStartedAt(), in.now())) {
                    Instant next = in.now().plus(in.budget().nextBackoff(in.budget().reconciliationAttempts() + 1));
                    return new Decision(Action.WAIT_AND_QUERY, "VISIBILITY_DELAY_WAIT", refs,
                        POLICY_VERSION, true, next, List.of("wait_visibility_window"), null);
                }
                if (!supportsIdemp) {
                    // Level C: Query Only — NOT_FOUND does NOT authorize blind retry!
                    if (in.budget().reconciliationAttempts() + 1 < in.budget().maxReconciliationAttempts()) {
                        Instant next = in.now().plus(in.budget().nextBackoff(in.budget().reconciliationAttempts() + 1));
                        return new Decision(Action.WAIT_AND_QUERY, "NOT_FOUND_RECHECK_REQUIRED", refs,
                            POLICY_VERSION, true, next, List.of("provider_query_retry"), null);
                    }
                    return new Decision(Action.REQUEST_HUMAN_REVIEW, "QUERY_NOT_FOUND_NO_SAFE_RETRY", refs,
                        POLICY_VERSION, false, null, List.of("human_verification"), "QUERY_NOT_FOUND_NO_SAFE_RETRY");
                }
                // Level A after visibility delay -> fall through to safe idempotency retry check
            }
        }

        // Level A (after NOT_FOUND past visibility delay) & Level B (Idempotency Only): check safe retry conditions
        if (supportsIdemp) {
            if (in.stopSwitchActive()) {
                return new Decision(Action.STOP_RECOVERY, "RECOVERY_STOP_SWITCH_ACTIVE", refs,
                    POLICY_VERSION, false, null, List.of("resume_recovery_worker"), null);
            }
            if (!caps.isIdempotencyKeyValid(in.effectCreatedAt(), in.now())) {
                return new Decision(Action.REQUEST_HUMAN_REVIEW, "IDEMPOTENCY_KEY_EXPIRED", refs,
                    POLICY_VERSION, false, null, List.of("human_verification"), "IDEMPOTENCY_KEY_EXPIRED");
            }
            if (in.budget().writeAttempts() >= in.budget().maxWriteAttempts()) {
                return new Decision(Action.REQUEST_HUMAN_REVIEW, "WRITE_ATTEMPT_BUDGET_EXHAUSTED", refs,
                    POLICY_VERSION, false, null, List.of("human_verification"), "WRITE_ATTEMPT_BUDGET_EXHAUSTED");
            }
            if (!in.authorizationValidForWrite()) {
                String authReason = in.authorizationErrorCode() != null
                    ? in.authorizationErrorCode() : "AUTHORIZATION_INVALID_FOR_RETRY";
                return new Decision(Action.REQUEST_HUMAN_REVIEW, authReason, refs,
                    POLICY_VERSION, false, null, List.of("valid_authorization"), authReason);
            }
            return new Decision(Action.RETRY_WITH_EXISTING_KEY, "SAFE_IDEMPOTENT_RETRY_ALLOWED", refs,
                POLICY_VERSION, true, in.now(),
                List.of("existing_idempotency_key", "matching_request_fingerprint", "execution_ownership"), null);
        }

        return new Decision(Action.REQUEST_HUMAN_REVIEW, "NO_SAFE_RECOVERY_PATH", refs,
            POLICY_VERSION, false, null, List.of("human_verification"), "NO_SAFE_RECOVERY_PATH");
    }
}
