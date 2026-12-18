package dev.nexus.commerce;

import java.util.Map;
import java.util.Set;
import org.springframework.stereotype.Component;

/**
 * Trusted, versioned Tool-to-Intent Mapping Registry (P3.3.03).
 * Maps distinct tool interfaces and direct API entries onto canonical operations.
 * Unrecognized write tools are rejected by default; never modifiable by LLM.
 */
@Component
final class ToolOperationMapping {
    static final String MAPPING_VERSION = "tool-mapping-v1";

    enum ResolverStrategy {
        BY_INTENT_ID,
        BY_ORDER_ITEM,
        BY_RETURN_LINE,
        BY_PROPOSAL_OR_RESOURCE
    }

    record Entry(
        String tool_name,
        String tool_version,
        String operation_type,
        String effect_classification,
        ResolverStrategy resource_resolver,
        String execution_endpoint,
        String mapping_version
    ) {}

    private final Map<String, Entry> mappings = Map.of(
        "execute_refund", new Entry(
            "execute_refund", "transaction-1", "REFUND", "WRITE",
            ResolverStrategy.BY_INTENT_ID, "/api/v1/transaction-tools/execute_refund", MAPPING_VERSION
        ),
        "refund_order_item", new Entry(
            "refund_order_item", "transaction-1", "REFUND", "WRITE",
            ResolverStrategy.BY_ORDER_ITEM, "/api/v1/transaction-tools/refund_order_item", MAPPING_VERSION
        ),
        "refund_return_line", new Entry(
            "refund_return_line", "transaction-1", "REFUND", "WRITE",
            ResolverStrategy.BY_RETURN_LINE, "/api/v1/transaction-tools/refund_return_line", MAPPING_VERSION
        ),
        "process_approved_refund", new Entry(
            "process_approved_refund", "transaction-1", "REFUND", "WRITE",
            ResolverStrategy.BY_PROPOSAL_OR_RESOURCE, "/api/v1/transaction-tools/process_approved_refund", MAPPING_VERSION
        ),
        "direct_api_refund", new Entry(
            "direct_api_refund", "api-v1", "REFUND", "WRITE",
            ResolverStrategy.BY_PROPOSAL_OR_RESOURCE, "/api/v1/intents/resolve", MAPPING_VERSION
        )
    );

    Entry requireRefundMapping(String toolName) {
        if (toolName == null || toolName.isBlank()) {
            throw ApiError.bad("UNMAPPED_WRITE_TOOL");
        }
        Entry entry = mappings.get(toolName.trim());
        if (entry == null || !"REFUND".equals(entry.operation_type())) {
            throw ApiError.bad("UNMAPPED_WRITE_TOOL");
        }
        return entry;
    }

    Set<String> registeredTools() {
        return mappings.keySet();
    }
}
