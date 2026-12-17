package dev.nexus.commerce;

import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;

/**
 * Isolated test-only fault injection hooks (F01-F08) for P3.1 crash-recovery verification
 * and future P3.2/P6 fault matrix evaluation.
 *
 * Disabled by default; requires NEXUS_TRANSACTION_FAULTS=true and ADMIN role to configure
 * dynamically, or explicit test environment variables. Never triggerable by ordinary Agent tools.
 */
@Component
@ConditionalOnProperty(name = "nexus.mode", havingValue = "commerce", matchIfMissing = true)
final class TransactionFaultInjector {
    private static final Logger LOG = LoggerFactory.getLogger(TransactionFaultInjector.class);

    static final Set<String> VALID_POINTS = Set.of(
        "F01", // After PREPARED commit, before Acquire Execution
        "F02", // After EXECUTING commit, before external HTTP send
        "F03", // After external provider commit, before response returns (forwarded to sandbox)
        "F04", // After external response received, before Record Outcome (Transaction C) commits
        "F05", // After EXTERNAL_CONFIRMED commit, before Local Finalization (Transaction D)
        "F06", // During Local Finalization (Transaction D) execution
        "F07", // Execution ownership contention window
        "F08"  // Stale owner late response simulation
    );

    record Rule(String point, String mode, boolean oneShot) {}

    private final boolean enabled;
    private final Map<String, Rule> rulesByOrder = new ConcurrentHashMap<>();

    TransactionFaultInjector(
        @Value("${NEXUS_TRANSACTION_FAULTS:false}") boolean enabled,
        @Value("${NEXUS_TRANSACTION_FAULT_SPEC:}") String initialSpec
    ) {
        this.enabled = enabled;
        if (enabled && initialSpec != null && !initialSpec.isBlank()) {
            // Format: ORDER_ID=F04:halt or ORDER_ID=F06:throw (comma-separated)
            for (String entry : initialSpec.split(",")) {
                String trimmed = entry.trim();
                int eq = trimmed.indexOf('=');
                if (eq > 0 && eq < trimmed.length() - 1) {
                    String orderId = trimmed.substring(0, eq).trim();
                    String rhs = trimmed.substring(eq + 1).trim();
                    String[] parts = rhs.split(":");
                    String point = parts[0].trim();
                    String mode = parts.length > 1 ? parts[1].trim() : "throw";
                    boolean oneShot = parts.length <= 2 || !"persist".equals(parts[2].trim());
                    if (VALID_POINTS.contains(point)) {
                        rulesByOrder.put(orderId, new Rule(point, mode, oneShot));
                    }
                }
            }
        }
    }

    boolean isEnabled() {
        return enabled;
    }

    void configure(String orderId, String point, String mode, boolean oneShot) {
        if (!enabled) {
            throw ApiError.denied();
        }
        if (orderId == null || orderId.isBlank() || !VALID_POINTS.contains(point)) {
            throw ApiError.bad("INVALID_FAULT_RULE");
        }
        String normalizedMode = (mode == null || mode.isBlank()) ? "throw" : mode;
        if (!Set.of("throw", "halt", "delay").contains(normalizedMode)) {
            throw ApiError.bad("INVALID_FAULT_MODE");
        }
        rulesByOrder.put(orderId, new Rule(point, normalizedMode, oneShot));
    }

    void clear(String orderId) {
        if (!enabled) {
            throw ApiError.denied();
        }
        if (orderId == null || orderId.isBlank()) {
            rulesByOrder.clear();
        } else {
            rulesByOrder.remove(orderId);
        }
    }

    boolean shouldInjectSandboxAfterCommit(String orderId) {
        if (!enabled) return false;
        Rule rule = rulesByOrder.get(orderId);
        if (rule != null && "F03".equals(rule.point())) {
            if (rule.oneShot()) {
                rulesByOrder.remove(orderId, rule);
            }
            return true;
        }
        return false;
    }

    void trigger(String point, String orderId, String effectId) {
        if (!enabled) return;
        Rule rule = rulesByOrder.get(orderId);
        if (rule == null || !rule.point().equals(point)) return;
        if (rule.oneShot()) {
            rulesByOrder.remove(orderId, rule);
        }
        LOG.warn("transaction.fault_injected point={} mode={} order={} effect={}", point, rule.mode(), orderId, effectId);
        switch (rule.mode()) {
            case "halt" -> Runtime.getRuntime().halt(99);
            case "delay" -> {
                try {
                    Thread.sleep(300);
                } catch (InterruptedException interrupted) {
                    Thread.currentThread().interrupt();
                }
            }
            default -> throw new InjectedFaultException(point);
        }
    }

    static final class InjectedFaultException extends RuntimeException {
        final String point;
        InjectedFaultException(String point) {
            super("INJECTED_FAULT_" + point);
            this.point = point;
        }
    }
}
