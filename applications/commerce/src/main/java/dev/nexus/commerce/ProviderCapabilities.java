package dev.nexus.commerce;

import java.time.Duration;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;

/**
 * Versioned, trusted Provider Capability Registry (P3.2.01).
 * Capabilities are scoped by (provider_id, operation_type, provider_account_ref).
 * Unregistered or unconfirmed capabilities default to conservative opaque settings.
 * Never modifiable by LLM, user chat, or ordinary Agent tools.
 */
@Component
@ConditionalOnProperty(name = "nexus.mode", havingValue = "commerce", matchIfMissing = true)
final class ProviderCapabilities {
    static final String PAYMENT_SANDBOX_ID = "payment-sandbox";
    static final String DEFAULT_OPERATION = "REFUND";
    static final String DEFAULT_ACCOUNT = "demo-sandbox-acct";

    enum Level {
        LEVEL_A, // Idempotency + Query
        LEVEL_B, // Idempotency Only
        LEVEL_C, // Query Only
        LEVEL_D  // Opaque Provider
    }

    record Contract(
        String provider_id,
        String operation_type,
        String provider_account_ref,
        String capability_version,
        String level,
        boolean supports_idempotency_key,
        String idempotency_scope,
        String idempotency_retention,
        long idempotency_ttl_seconds,
        String idempotency_concurrent_behavior,
        boolean supports_lookup_by_reference,
        boolean supports_lookup_by_idempotency_key,
        String lookup_consistency,
        long lookup_visibility_delay_ms,
        boolean supports_pending_status,
        boolean supports_final_negative_evidence,
        boolean supports_webhook,
        boolean supports_cancellation,
        boolean supports_compensation,
        String capability_source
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

        boolean isIdempotencyKeyValid(Instant createdAt, Instant now) {
            if (!supports_idempotency_key || "NONE".equals(idempotency_retention)) {
                return false;
            }
            if ("PERSISTENT_DB".equals(idempotency_retention) && idempotency_ttl_seconds <= 0) {
                return true;
            }
            if (idempotency_ttl_seconds <= 0 || createdAt == null) {
                return false;
            }
            return createdAt.plusSeconds(idempotency_ttl_seconds).isAfter(now);
        }

        boolean withinVisibilityDelay(Instant attemptStartedAt, Instant now) {
            if (lookup_visibility_delay_ms <= 0 || attemptStartedAt == null) {
                return false;
            }
            return Duration.between(attemptStartedAt, now).toMillis() < lookup_visibility_delay_ms;
        }

        Map<String, Object> toMap() {
            Map<String, Object> map = new LinkedHashMap<>();
            map.put("provider_id", provider_id);
            map.put("operation_type", operation_type);
            map.put("provider_account_ref", provider_account_ref);
            map.put("capability_version", capability_version);
            map.put("level", level);
            map.put("supports_idempotency_key", supports_idempotency_key);
            map.put("supports_idempotency", supports_idempotency_key);
            map.put("idempotency_scope", idempotency_scope);
            map.put("idempotency_retention", idempotency_retention);
            map.put("idempotency_ttl_seconds", idempotency_ttl_seconds);
            map.put("idempotency_concurrent_behavior", idempotency_concurrent_behavior);
            map.put("supports_lookup_by_reference", supports_lookup_by_reference);
            map.put("supports_lookup_by_idempotency_key", supports_lookup_by_idempotency_key);
            map.put("supports_lookup_by_key", supports_lookup_by_idempotency_key);
            map.put("lookup_consistency", lookup_consistency);
            map.put("lookup_visibility_delay_ms", lookup_visibility_delay_ms);
            map.put("supports_pending_status", supports_pending_status);
            map.put("supports_final_negative_evidence", supports_final_negative_evidence);
            map.put("supports_webhook", supports_webhook);
            map.put("supports_cancellation", supports_cancellation);
            map.put("supports_compensation", supports_compensation);
            map.put("capability_source", capability_source);
            return map;
        }
    }

    private final boolean testConfigEnabled;
    private final Map<String, Contract> registry = new ConcurrentHashMap<>();

    @Autowired
    ProviderCapabilities(
        @Value("${NEXUS_TRANSACTION_FAULTS:false}") boolean testConfigEnabled,
        @Value("${NEXUS_PAYMENT_CAPABILITY_LEVEL:LEVEL_A}") String initialLevel
    ) {
        this.testConfigEnabled = testConfigEnabled;
        Level level = parseLevel(initialLevel);
        registry.put(key(PAYMENT_SANDBOX_ID, DEFAULT_OPERATION, DEFAULT_ACCOUNT),
            preset(PAYMENT_SANDBOX_ID, DEFAULT_OPERATION, DEFAULT_ACCOUNT, level, "v1", 0, 0));
    }

    ProviderCapabilities() {
        this(false, "LEVEL_A");
    }

    private static String key(String providerId, String operationType, String accountRef) {
        return providerId + "|" + operationType + "|" + accountRef;
    }

    static Level parseLevel(String raw) {
        if (raw == null || raw.isBlank()) return Level.LEVEL_A;
        try {
            return Level.valueOf(raw.trim().toUpperCase());
        } catch (IllegalArgumentException invalid) {
            return Level.LEVEL_D; // Conservative fallback on unknown level
        }
    }

    static Contract preset(
        String providerId,
        String operationType,
        String accountRef,
        Level level,
        String version,
        long idempotencyTtlSeconds,
        long visibilityDelayMs
    ) {
        return switch (level) {
            case LEVEL_A -> new Contract(
                providerId, operationType, accountRef, version, Level.LEVEL_A.name(),
                true, "TENANT_PAYMENT_KEY", idempotencyTtlSeconds > 0 ? "WINDOWED" : "PERSISTENT_DB",
                idempotencyTtlSeconds, "RETURN_ORIGINAL_RESULT",
                true, false, visibilityDelayMs > 0 ? "EVENTUAL" : "STRONG_READ_AFTER_WRITE",
                visibilityDelayMs, true, false, true, false, false,
                "verified:payment-sandbox-level-a"
            );
            case LEVEL_B -> new Contract(
                providerId, operationType, accountRef, version, Level.LEVEL_B.name(),
                true, "TENANT_PAYMENT_KEY", idempotencyTtlSeconds > 0 ? "WINDOWED" : "PERSISTENT_DB",
                idempotencyTtlSeconds, "RETURN_ORIGINAL_RESULT",
                false, false, "UNKNOWN",
                0, false, false, false, false, false,
                "verified:payment-sandbox-level-b"
            );
            case LEVEL_C -> new Contract(
                providerId, operationType, accountRef, version, Level.LEVEL_C.name(),
                false, "NONE", "NONE",
                0, "DUPLICATE_ALLOWED",
                true, false, visibilityDelayMs > 0 ? "EVENTUAL" : "STRONG_READ_AFTER_WRITE",
                visibilityDelayMs, true, false, true, false, false,
                "verified:payment-sandbox-level-c"
            );
            case LEVEL_D -> new Contract(
                providerId, operationType, accountRef, version, Level.LEVEL_D.name(),
                false, "NONE", "NONE",
                0, "UNKNOWN",
                false, false, "UNKNOWN",
                0, false, false, false, false, false,
                "verified:payment-sandbox-level-d"
            );
        };
    }

    /**
     * Conservative opaque fallback when a provider/operation/account is unknown.
     */
    Contract conservativeOpaque(String providerId, String operationType, String accountRef) {
        return new Contract(
            providerId == null || providerId.isBlank() ? "unknown" : providerId,
            operationType == null || operationType.isBlank() ? DEFAULT_OPERATION : operationType,
            accountRef == null || accountRef.isBlank() ? DEFAULT_ACCOUNT : accountRef,
            "unverified-v0",
            Level.LEVEL_D.name(),
            false, "NONE", "NONE", 0, "UNKNOWN",
            false, false, "UNKNOWN", 0,
            false, false, false, false, false,
            "conservative-fallback:unregistered"
        );
    }

    Contract get(String providerId) {
        return get(providerId, DEFAULT_OPERATION, DEFAULT_ACCOUNT);
    }

    Contract get(String providerId, String operationType, String accountRef) {
        String op = operationType == null || operationType.isBlank() ? DEFAULT_OPERATION : operationType;
        String acct = accountRef == null || accountRef.isBlank() ? DEFAULT_ACCOUNT : accountRef;
        Contract contract = registry.get(key(providerId, op, acct));
        if (contract == null) {
            throw ApiError.missing("PROVIDER_NOT_FOUND");
        }
        return contract;
    }

    Contract resolveOrOpaque(String providerId, String operationType, String accountRef) {
        String op = operationType == null || operationType.isBlank() ? DEFAULT_OPERATION : operationType;
        String acct = accountRef == null || accountRef.isBlank() ? DEFAULT_ACCOUNT : accountRef;
        return registry.getOrDefault(key(providerId, op, acct), conservativeOpaque(providerId, op, acct));
    }

    Map<String, Object> asMap(String providerId) {
        return get(providerId).toMap();
    }

    /**
     * Isolated test-only mode configuration (ADMIN + NEXUS_TRANSACTION_FAULTS=true).
     */
    Contract configureMode(
        String providerId,
        String levelName,
        String version,
        long idempotencyTtlSeconds,
        long visibilityDelayMs
    ) {
        if (!testConfigEnabled) {
            throw ApiError.denied();
        }
        Level level = parseLevel(levelName);
        String ver = (version == null || version.isBlank()) ? "v1" : version.trim();
        Contract updated = preset(providerId, DEFAULT_OPERATION, DEFAULT_ACCOUNT, level, ver, idempotencyTtlSeconds, visibilityDelayMs);
        registry.put(key(providerId, DEFAULT_OPERATION, DEFAULT_ACCOUNT), updated);
        return updated;
    }
}
