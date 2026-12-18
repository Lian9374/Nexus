package dev.nexus.commerce;

import static org.junit.jupiter.api.Assertions.*;

import java.time.Instant;
import org.junit.jupiter.api.Test;

class RecoveryPolicyEngineTest {
    private final RecoveryPolicyEngine engine = new RecoveryPolicyEngine();
    private final Instant now = Instant.parse("2026-12-18T10:00:00Z");

    private RecoveryPolicyEngine.Budget budget(int recon, int maxRecon, int writes, int maxWrites) {
        return new RecoveryPolicyEngine.Budget(
            recon, maxRecon, writes, maxWrites, 0, 10, now.plusSeconds(600), 500, 8000
        );
    }

    @Test
    void levelAQueriesFirstThenAllowsSafeRetryOnlyWhenKeyValidAndAuthorized() {
        var caps = ProviderCapabilities.preset("payment-sandbox", "REFUND", "demo-sandbox-acct",
            ProviderCapabilities.Level.LEVEL_A, "v1", 300, 0);

        // No evidence yet -> QUERY_PROVIDER
        var d1 = engine.evaluate(new RecoveryPolicyEngine.Input(
            "UNKNOWN", "NOT_STARTED", "v1", now.minusSeconds(10), now.minusSeconds(10),
            caps, null, null, null, true, null, false, budget(0, 5, 1, 2), now
        ));
        assertEquals(RecoveryPolicyEngine.Action.QUERY_PROVIDER, d1.action());

        // Confirmed evidence -> FINALIZE_LOCAL_STATE
        var d2 = engine.evaluate(new RecoveryPolicyEngine.Input(
            "UNKNOWN", "NOT_STARTED", "v1", now.minusSeconds(10), now.minusSeconds(10),
            caps, "ev-1", "EFFECT_CONFIRMED", null, false, "APPROVAL_EXPIRED", false, budget(1, 5, 1, 2), now
        ));
        assertEquals(RecoveryPolicyEngine.Action.FINALIZE_LOCAL_STATE, d2.action());

        // NOT_FOUND with valid key and authorization -> RETRY_WITH_EXISTING_KEY
        var d3 = engine.evaluate(new RecoveryPolicyEngine.Input(
            "UNKNOWN", "NOT_STARTED", "v1", now.minusSeconds(10), now.minusSeconds(10),
            caps, "ev-2", "NOT_FOUND", null, true, null, false, budget(1, 5, 1, 2), now
        ));
        assertEquals(RecoveryPolicyEngine.Action.RETRY_WITH_EXISTING_KEY, d3.action());

        // Expired idempotency key -> REQUEST_HUMAN_REVIEW (never generate new key)
        var d4 = engine.evaluate(new RecoveryPolicyEngine.Input(
            "UNKNOWN", "NOT_STARTED", "v1", now.minusSeconds(400), now.minusSeconds(400),
            caps, "ev-2", "NOT_FOUND", null, true, null, false, budget(1, 5, 1, 2), now
        ));
        assertEquals(RecoveryPolicyEngine.Action.REQUEST_HUMAN_REVIEW, d4.action());
        assertEquals("IDEMPOTENCY_KEY_EXPIRED", d4.manualReviewReason());
    }

    @Test
    void levelBAllowsSafeRetryOnlyWithValidAuthAndStopSwitchOff() {
        var caps = ProviderCapabilities.preset("payment-sandbox", "REFUND", "demo-sandbox-acct",
            ProviderCapabilities.Level.LEVEL_B, "v1", 0, 0);

        var ok = engine.evaluate(new RecoveryPolicyEngine.Input(
            "UNKNOWN", "NOT_STARTED", "v1", now.minusSeconds(10), now.minusSeconds(10),
            caps, null, null, null, true, null, false, budget(0, 5, 1, 2), now
        ));
        assertEquals(RecoveryPolicyEngine.Action.RETRY_WITH_EXISTING_KEY, ok.action());

        var revoked = engine.evaluate(new RecoveryPolicyEngine.Input(
            "UNKNOWN", "NOT_STARTED", "v1", now.minusSeconds(10), now.minusSeconds(10),
            caps, null, null, null, false, "APPROVAL_REVOKED", false, budget(0, 5, 1, 2), now
        ));
        assertEquals(RecoveryPolicyEngine.Action.REQUEST_HUMAN_REVIEW, revoked.action());
        assertEquals("APPROVAL_REVOKED", revoked.manualReviewReason());

        var stopped = engine.evaluate(new RecoveryPolicyEngine.Input(
            "UNKNOWN", "NOT_STARTED", "v1", now.minusSeconds(10), now.minusSeconds(10),
            caps, null, null, null, true, null, true, budget(0, 5, 1, 2), now
        ));
        assertEquals(RecoveryPolicyEngine.Action.STOP_RECOVERY, stopped.action());
    }

    @Test
    void levelCNeverBlindlyRetriesOnNotFoundAndLevelDAlwaysHandsOff() {
        var levelC = ProviderCapabilities.preset("payment-sandbox", "REFUND", "demo-sandbox-acct",
            ProviderCapabilities.Level.LEVEL_C, "v1", 0, 2000);
        var wait = engine.evaluate(new RecoveryPolicyEngine.Input(
            "UNKNOWN", "NOT_STARTED", "v1", now.minusSeconds(1), now.minusSeconds(1),
            levelC, "ev-3", "NOT_FOUND", null, true, null, false, budget(1, 5, 1, 2), now
        ));
        assertEquals(RecoveryPolicyEngine.Action.WAIT_AND_QUERY, wait.action());

        var levelD = ProviderCapabilities.preset("payment-sandbox", "REFUND", "demo-sandbox-acct",
            ProviderCapabilities.Level.LEVEL_D, "v1", 0, 0);
        var handoff = engine.evaluate(new RecoveryPolicyEngine.Input(
            "UNKNOWN", "NOT_STARTED", "v1", now.minusSeconds(1), now.minusSeconds(1),
            levelD, null, null, null, true, null, false, budget(0, 5, 1, 2), now
        ));
        assertEquals(RecoveryPolicyEngine.Action.REQUEST_HUMAN_REVIEW, handoff.action());
        assertEquals("PROVIDER_OPAQUE_NO_SAFE_RECOVERY", handoff.manualReviewReason());
    }

    @Test
    void conflictVersionDriftAndBudgetExhaustionTriggerHumanReview() {
        var caps = ProviderCapabilities.preset("payment-sandbox", "REFUND", "demo-sandbox-acct",
            ProviderCapabilities.Level.LEVEL_A, "v2", 0, 0);

        var conflict = engine.evaluate(new RecoveryPolicyEngine.Input(
            "UNKNOWN", "NOT_STARTED", "v2", now.minusSeconds(10), now.minusSeconds(10),
            caps, "ev-c", "CONFLICT", "EVIDENCE_CONFLICT_AMOUNT", true, null, false, budget(1, 5, 1, 2), now
        ));
        assertEquals(RecoveryPolicyEngine.Action.REQUEST_HUMAN_REVIEW, conflict.action());
        assertEquals("EVIDENCE_CONFLICT_AMOUNT", conflict.manualReviewReason());

        var drift = engine.evaluate(new RecoveryPolicyEngine.Input(
            "UNKNOWN", "NOT_STARTED", "v1", now.minusSeconds(10), now.minusSeconds(10),
            caps, null, null, null, true, null, false, budget(0, 5, 1, 2), now
        ));
        assertEquals(RecoveryPolicyEngine.Action.REQUEST_HUMAN_REVIEW, drift.action());
        assertEquals("CAPABILITY_VERSION_CHANGED", drift.manualReviewReason());

        var exhausted = engine.evaluate(new RecoveryPolicyEngine.Input(
            "UNKNOWN", "NOT_STARTED", "v2", now.minusSeconds(10), now.minusSeconds(10),
            caps, "ev-p", "PROVIDER_PENDING", null, true, null, false, budget(5, 5, 1, 2), now
        ));
        assertEquals(RecoveryPolicyEngine.Action.REQUEST_HUMAN_REVIEW, exhausted.action());
        assertEquals("RECOVERY_BUDGET_EXHAUSTED", exhausted.manualReviewReason());
    }
}
