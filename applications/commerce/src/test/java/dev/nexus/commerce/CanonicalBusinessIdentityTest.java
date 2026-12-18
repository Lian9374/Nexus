package dev.nexus.commerce;

import static org.junit.jupiter.api.Assertions.*;

import org.junit.jupiter.api.Test;

class CanonicalBusinessIdentityTest {
    @Test
    void normalizesCanonicalIdentityAcrossCaseAndIsolatesTenantsAndObligations() {
        var a = CanonicalBusinessIdentity.forRefundReturnLine("demo", "ord-1024", "item-001", "ret-ord-1024", "pay-1024");
        var b = CanonicalBusinessIdentity.forRefundReturnLine("DEMO", "ORD-1024", "ITEM-001", "RET-ORD-1024", "PAY-1024");
        assertEquals(a.serialize(), b.serialize());
        assertEquals(a.fingerprint(), b.fingerprint());

        var otherTenant = CanonicalBusinessIdentity.forRefundReturnLine("other", "ORD-1024", "ITEM-001", "RET-ORD-1024", "PAY-1024");
        assertNotEquals(a.fingerprint(), otherTenant.fingerprint());

        var otherItem = CanonicalBusinessIdentity.forRefundReturnLine("demo", "ORD-1024", "ITEM-002", "RET-ORD-1024-2", "PAY-1024");
        assertNotEquals(a.fingerprint(), otherItem.fingerprint());
    }

    @Test
    void normalizesAmountsAndRejectsAmbiguity() {
        var m1 = CanonicalBusinessIdentity.normalizeAmount(29900L, null, "cny");
        var m2 = CanonicalBusinessIdentity.normalizeAmount(null, "299 CNY", null);
        var m3 = CanonicalBusinessIdentity.normalizeAmount(null, "299.00 CNY", "CNY");
        assertEquals(29900L, m1.amountMinor());
        assertEquals("CNY", m1.currency());
        assertEquals(m1, m2);
        assertEquals(m1, m3);

        // Ambiguous unit (no currency) rejected
        assertThrows(ApiError.class, () -> CanonicalBusinessIdentity.normalizeAmount(null, "299.00", null));
        // Conflicting minor vs major rejected
        assertThrows(ApiError.class, () -> CanonicalBusinessIdentity.normalizeAmount(29800L, "299.00 CNY", "CNY"));
        // Invalid precision rejected
        assertThrows(ApiError.class, () -> CanonicalBusinessIdentity.normalizeAmount(null, "299.001 CNY", null));
    }

    @Test
    void toolOperationMappingRejectsUnmappedTools() {
        var mapping = new ToolOperationMapping();
        assertEquals("REFUND", mapping.requireRefundMapping("execute_refund").operation_type());
        assertEquals("REFUND", mapping.requireRefundMapping("refund_order_item").operation_type());
        assertEquals("REFUND", mapping.requireRefundMapping("refund_return_line").operation_type());
        assertThrows(ApiError.class, () -> mapping.requireRefundMapping("arbitrary_refund_alias"));
    }
}
