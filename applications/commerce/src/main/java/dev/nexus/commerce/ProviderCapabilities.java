package dev.nexus.commerce;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;

/**
 * Trusted provider capability contract used to describe external payment system
 * idempotency and lookup properties. P3.2 builds capability-aware recovery on top of this.
 */
@Component
@ConditionalOnProperty(name = "nexus.mode", havingValue = "commerce", matchIfMissing = true)
final class ProviderCapabilities {
    record Contract(
        String provider_id,
        boolean supports_idempotency_key,
        boolean supports_lookup_by_reference,
        boolean supports_lookup_by_idempotency_key,
        String idempotency_retention,
        String lookup_consistency,
        boolean supports_cancellation,
        boolean supports_compensation,
        String capability_version
    ) {
        Contract {
            if (provider_id == null || provider_id.isBlank()) {
                throw new IllegalArgumentException("provider_id is required");
            }
            if (!Set.of("NONE", "WINDOWED", "PERSISTENT_DB").contains(idempotency_retention)) {
                throw new IllegalArgumentException("Invalid idempotency_retention: " + idempotency_retention);
            }
            if (!Set.of("STRONG_READ_AFTER_WRITE", "EVENTUAL", "UNKNOWN").contains(lookup_consistency)) {
                throw new IllegalArgumentException("Invalid lookup_consistency: " + lookup_consistency);
            }
            if (capability_version == null || capability_version.isBlank()) {
                throw new IllegalArgumentException("capability_version is required");
            }
        }

        Map<String, Object> toMap() {
            Map<String, Object> map = new LinkedHashMap<>();
            map.put("provider_id", provider_id);
            map.put("supports_idempotency_key", supports_idempotency_key);
            map.put("supports_lookup_by_reference", supports_lookup_by_reference);
            map.put("supports_lookup_by_idempotency_key", supports_lookup_by_idempotency_key);
            map.put("idempotency_retention", idempotency_retention);
            map.put("lookup_consistency", lookup_consistency);
            map.put("supports_cancellation", supports_cancellation);
            map.put("supports_compensation", supports_compensation);
            map.put("capability_version", capability_version);
            return map;
        }
    }

    static final String PAYMENT_SANDBOX_ID = "payment-sandbox";

    /**
     * Declared strictly from PaymentSandbox.java's verified behavior:
     * - UNIQUE(tenant, payment_id, idempotency_key) in persistent PostgreSQL
     * - Lookup by refund ID and merchant_reference via /api/v1/refunds
     * - No lookup endpoint by idempotency_key yet
     * - No refund cancellation or compensation API
     */
    private final Map<String, Contract> registry = Map.of(
        PAYMENT_SANDBOX_ID,
        new Contract(
            PAYMENT_SANDBOX_ID,
            true,
            true,
            false,
            "PERSISTENT_DB",
            "STRONG_READ_AFTER_WRITE",
            false,
            false,
            "v1"
        )
    );

    Contract get(String providerId) {
        Contract contract = registry.get(providerId);
        if (contract == null) {
            throw ApiError.missing("PROVIDER_NOT_FOUND");
        }
        return contract;
    }

    Map<String, Object> asMap(String providerId) {
        return get(providerId).toMap();
    }
}
