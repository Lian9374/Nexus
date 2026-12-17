package dev.nexus.commerce;

import java.math.BigInteger;
import java.util.Map;

final class RefundRules {
    private static final Map<String,String> NEXT = Map.of(
        "REQUESTED","APPROVED", "APPROVED","RETURN_IN_TRANSIT",
        "RETURN_IN_TRANSIT","RECEIVED", "RECEIVED","INSPECTION_PENDING"
    );
    private RefundRules() {}
    static boolean allowsTransition(String from,String to) {
        return to.equals(NEXT.get(from)) || ("INSPECTION_PENDING".equals(from)
            && ("ACCEPTED".equals(to) || "REJECTED".equals(to)));
    }
    static long prorate(long paid,int returned,int units) {
        if(paid<0 || returned<=0 || units<=0 || returned>units)
            throw ApiError.bad("INVALID_RETURN_QUANTITY");
        return BigInteger.valueOf(paid).multiply(BigInteger.valueOf(returned))
            .divide(BigInteger.valueOf(units)).longValueExact();
    }
}
