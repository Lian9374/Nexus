package dev.nexus.commerce;

import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class RefundRulesTest {
    @Test void proratesNetPaidWithoutOverflowOrRoundingUp() {
        assertEquals(3333,RefundRules.prorate(10001,1,3));
        assertEquals(10001,RefundRules.prorate(10001,3,3));
        assertEquals(Long.MAX_VALUE,RefundRules.prorate(Long.MAX_VALUE,10,10));
        assertThrows(ApiError.class,()->RefundRules.prorate(100,4,3));
    }
    @Test void warehouseCannotSkipInspection() {
        assertTrue(RefundRules.allowsTransition("RECEIVED","INSPECTION_PENDING"));
        assertTrue(RefundRules.allowsTransition("INSPECTION_PENDING","REJECTED"));
        assertFalse(RefundRules.allowsTransition("RECEIVED","ACCEPTED"));
        assertFalse(RefundRules.allowsTransition("ACCEPTED","REJECTED"));
    }
}
