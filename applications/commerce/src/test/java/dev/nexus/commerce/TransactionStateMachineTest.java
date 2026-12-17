package dev.nexus.commerce;

import static org.junit.jupiter.api.Assertions.*;

import org.junit.jupiter.api.Test;

class TransactionStateMachineTest {
    @Test
    void enforcesLegalDurableTransitions() {
        assertTrue(TransactionStateMachine.canTransition("PREPARED", "EXECUTING"));
        assertTrue(TransactionStateMachine.canTransition("EXECUTING", "EXTERNAL_CONFIRMED"));
        assertTrue(TransactionStateMachine.canTransition("EXECUTING", "NO_EFFECT_CONFIRMED"));
        assertTrue(TransactionStateMachine.canTransition("EXECUTING", "UNKNOWN"));
        assertTrue(TransactionStateMachine.canTransition("EXTERNAL_CONFIRMED", "FINALIZING"));
        assertTrue(TransactionStateMachine.canTransition("EXTERNAL_CONFIRMED", "FINALIZATION_PENDING"));
        assertTrue(TransactionStateMachine.canTransition("FINALIZING", "COMMITTED"));
        assertTrue(TransactionStateMachine.canTransition("FINALIZING", "FINALIZATION_PENDING"));
        assertTrue(TransactionStateMachine.canTransition("FINALIZATION_PENDING", "FINALIZING"));
        assertTrue(TransactionStateMachine.canTransition("FINALIZATION_PENDING", "COMMITTED"));
        assertTrue(TransactionStateMachine.canTransition("UNKNOWN", "RECONCILIATION_REQUIRED"));

        // Forbidden transitions
        assertFalse(TransactionStateMachine.canTransition("UNKNOWN", "FAILED"));
        assertFalse(TransactionStateMachine.canTransition("UNKNOWN", "NO_EFFECT_CONFIRMED"));
        assertFalse(TransactionStateMachine.canTransition("UNKNOWN", "PREPARED"));
        assertFalse(TransactionStateMachine.canTransition("COMMITTED", "PREPARED"));
        assertFalse(TransactionStateMachine.canTransition("COMMITTED", "EXECUTING"));
        assertFalse(TransactionStateMachine.canTransition("EXTERNAL_CONFIRMED", "EXECUTING"));
        assertFalse(TransactionStateMachine.canTransition("PREPARED", "COMMITTED"));
        assertThrows(ApiError.class, () -> TransactionStateMachine.requireTransition("UNKNOWN", "FAILED"));
        assertThrows(ApiError.class, () -> TransactionStateMachine.requireTransition("COMMITTED", "PREPARED"));
    }

    @Test
    void validatesPaymentSandboxProviderCapabilities() {
        ProviderCapabilities capabilities = new ProviderCapabilities();
        ProviderCapabilities.Contract contract = capabilities.get(ProviderCapabilities.PAYMENT_SANDBOX_ID);
        assertEquals("payment-sandbox", contract.provider_id());
        assertTrue(contract.supports_idempotency_key());
        assertTrue(contract.supports_lookup_by_reference());
        assertFalse(contract.supports_lookup_by_idempotency_key());
        assertEquals("PERSISTENT_DB", contract.idempotency_retention());
        assertEquals("STRONG_READ_AFTER_WRITE", contract.lookup_consistency());
        assertFalse(contract.supports_cancellation());
        assertFalse(contract.supports_compensation());
        assertThrows(ApiError.class, () -> capabilities.get("unknown-provider"));
    }

    @Test
    void faultInjectorDisabledByDefault() {
        TransactionFaultInjector disabled = new TransactionFaultInjector(false, "ORD-1024=F04:halt");
        assertFalse(disabled.isEnabled());
        assertFalse(disabled.shouldInjectSandboxAfterCommit("ORD-1024"));
        assertDoesNotThrow(() -> disabled.trigger("F04", "ORD-1024", "effect-1"));
        assertThrows(ApiError.class, () -> disabled.configure("ORD-1024", "F04", "throw", true));
    }
}
