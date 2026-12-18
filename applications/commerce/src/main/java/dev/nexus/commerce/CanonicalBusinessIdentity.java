package dev.nexus.commerce;

import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Deterministic, versioned Canonical Business Identity and Semantic Normalizer (P3.3.01 / P3.3.02).
 *
 * Canonical Identity identifies WHICH business obligation is being acted upon (excluding amount,
 * tool call ID, run ID, session ID, and trace ID), while Request Fingerprint captures the exact
 * authorized payload (amount, currency, quantity, policy, approval).
 */
record CanonicalBusinessIdentity(
    String tenant_id,
    String operation_type,
    String business_resource_type,
    String business_obligation_id,
    String order_id,
    String order_item_id,
    String return_line_id,
    String payment_reference,
    String authorized_operation_unit,
    String identity_schema_version
) {
    static final String SCHEMA_VERSION = "v1";
    private static final Pattern MAJOR_WITH_CURRENCY = Pattern.compile("^([0-9]+(?:\\.[0-9]{1,2})?)\\s*([A-Za-z]{3})$");
    private static final Pattern MAJOR_NUMBER_ONLY = Pattern.compile("^([0-9]+(?:\\.[0-9]{1,2})?)$");

    static CanonicalBusinessIdentity forRefundReturnLine(
        String tenant,
        String orderId,
        String itemId,
        String returnId,
        String paymentId
    ) {
        String t = normalizeTenant(tenant);
        String o = normalizeId(orderId, "ORDER_ID");
        String i = normalizeId(itemId, "ITEM_ID");
        String r = normalizeId(returnId, "RETURN_ID");
        String p = normalizeId(paymentId, "PAYMENT_ID");
        String obligation = "return_line:" + r;
        return new CanonicalBusinessIdentity(
            t, "REFUND", "RETURN_LINE", obligation, o, i, r, p, obligation, SCHEMA_VERSION
        );
    }

    String serialize() {
        return identity_schema_version
            + "|tenant=" + tenant_id
            + "|op=" + operation_type
            + "|res=" + business_resource_type
            + "|obligation=" + business_obligation_id
            + "|order=" + order_id
            + "|item=" + order_item_id
            + "|return=" + return_line_id
            + "|payment=" + payment_reference;
    }

    String fingerprint() {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] bytes = serialize().getBytes(StandardCharsets.UTF_8);
            return HexFormat.of().formatHex(digest.digest(bytes));
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException(impossible);
        }
    }

    Map<String, Object> toMap() {
        Map<String, Object> map = new LinkedHashMap<>();
        map.put("tenant_id", tenant_id);
        map.put("operation_type", operation_type);
        map.put("business_resource_type", business_resource_type);
        map.put("business_obligation_id", business_obligation_id);
        map.put("order_id", order_id);
        map.put("order_item_id", order_item_id);
        map.put("return_line_id", return_line_id);
        map.put("payment_reference", payment_reference);
        map.put("authorized_operation_unit", authorized_operation_unit);
        map.put("identity_schema_version", identity_schema_version);
        map.put("identity_fingerprint", fingerprint());
        return map;
    }

    // --- Semantic Normalization helpers (P3.3.02) ---

    static String normalizeTenant(String raw) {
        if (raw == null || raw.isBlank()) throw ApiError.bad("INVALID_TENANT");
        return raw.trim().toLowerCase(Locale.ROOT);
    }

    static String normalizeId(String raw, String field) {
        if (raw == null || raw.isBlank()) throw ApiError.bad("INVALID_" + field);
        String trimmed = raw.trim();
        if (trimmed.length() > 80) throw ApiError.bad("INVALID_" + field);
        return trimmed.toUpperCase(Locale.ROOT);
    }

    static String normalizeSku(String raw) {
        if (raw == null || raw.isBlank()) return null;
        return raw.trim().toLowerCase(Locale.ROOT);
    }

    static String normalizeCurrency(String raw) {
        if (raw == null || raw.isBlank()) return null;
        String upper = raw.trim().toUpperCase(Locale.ROOT);
        if (!upper.matches("[A-Z]{3}")) {
            throw ApiError.bad("INVALID_CURRENCY");
        }
        return upper;
    }

    record NormalizedAmount(Long amountMinor, String currency) {}

    /**
     * Deterministically normalize amount representations:
     * - Explicit minor units (e.g. 29900)
     * - Explicit major string with currency (e.g. "299 CNY", "299.00 CNY")
     * - Explicit major string + separate explicit currency (e.g. "299.00" + "CNY")
     * Rejects ambiguous units, precision > 2 decimals, or conflicting minor vs major values.
     */
    static NormalizedAmount normalizeAmount(Long amountMinor, String amountExpr, String currencyRaw) {
        String currency = normalizeCurrency(currencyRaw);
        Long parsedFromExpr = null;

        if (amountExpr != null && !amountExpr.isBlank()) {
            String trimmed = amountExpr.trim();
            Matcher withCur = MAJOR_WITH_CURRENCY.matcher(trimmed);
            Matcher numOnly = MAJOR_NUMBER_ONLY.matcher(trimmed);
            if (withCur.matches()) {
                String exprCur = withCur.group(2).toUpperCase(Locale.ROOT);
                if (currency != null && !currency.equals(exprCur)) {
                    throw ApiError.bad("AMBIGUOUS_AMOUNT_CURRENCY");
                }
                currency = exprCur;
                parsedFromExpr = toMinorUnits(withCur.group(1));
            } else if (numOnly.matches()) {
                if (currency == null) {
                    throw ApiError.bad("AMBIGUOUS_AMOUNT_UNIT");
                }
                parsedFromExpr = toMinorUnits(numOnly.group(1));
            } else {
                throw ApiError.bad("AMBIGUOUS_AMOUNT_FORMAT");
            }
        }

        if (amountMinor != null && amountMinor <= 0) {
            throw ApiError.bad("INVALID_AMOUNT");
        }
        if (amountMinor != null && parsedFromExpr != null && !amountMinor.equals(parsedFromExpr)) {
            throw ApiError.bad("CONFLICTING_AMOUNT_REPRESENTATIONS");
        }
        Long finalMinor = amountMinor != null ? amountMinor : parsedFromExpr;
        return new NormalizedAmount(finalMinor, currency);
    }

    private static long toMinorUnits(String major) {
        BigDecimal bd = new BigDecimal(major).movePointRight(2);
        long minor = bd.longValueExact();
        if (minor <= 0) throw ApiError.bad("INVALID_AMOUNT");
        return minor;
    }
}
