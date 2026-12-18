package dev.nexus.commerce;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Service;

/**
 * Controlled Compensation Contract & Boundary Evaluator (P3.4.12).
 *
 * Explicitly distinguishes local cancellation before external dispatch (PREPARED -> release reservation)
 * from external compensation (which requires real provider capability + independent authorization).
 * Never fabricates refund reversals when Payment Provider does not support them.
 */
@Service
@ConditionalOnProperty(name = "nexus.mode", havingValue = "commerce", matchIfMissing = true)
class CompensationContract {
    private final Commerce commerce;
    private final ProviderCapabilities providerCapabilities;

    CompensationContract(Commerce commerce, ProviderCapabilities providerCapabilities) {
        this.commerce = commerce;
        this.providerCapabilities = providerCapabilities;
    }

    Map<String, Object> evaluate(Identity.Actor actor, String effectId) {
        var effect = commerce.one("EFFECT_NOT_FOUND",
            "SELECT * FROM transaction_effects WHERE tenant=? AND id=?", actor.tenant(), effectId);
        commerce.order(actor, Objects.toString(effect.get("order_id")));
        String state = Objects.toString(effect.get("status"));
        String providerId = Objects.toString(effect.get("provider"), ProviderCapabilities.PAYMENT_SANDBOX_ID);
        ProviderCapabilities.Contract caps = providerCapabilities.resolveOrOpaque(
            providerId, Objects.toString(effect.get("operation_type"), "REFUND"),
            Objects.toString(effect.get("provider_account_ref"), ProviderCapabilities.DEFAULT_ACCOUNT)
        );

        Map<String, Object> contract = new LinkedHashMap<>();
        contract.put("original_effect_id", effectId);
        contract.put("current_state", state);
        contract.put("provider_id", providerId);
        contract.put("provider_supports_cancellation", caps.supports_cancellation());
        contract.put("provider_supports_compensation", caps.supports_compensation());

        if ("PREPARED".equals(state)) {
            contract.put("compensation_operation_type", "LOCAL_CANCEL_RESERVATION");
            contract.put("is_external_compensation", false);
            contract.put("supported", true);
            contract.put("required_authorization", "CUSTOMER_OR_ADMIN");
            contract.put("preconditions", List.of("status=PREPARED", "attempt_count=0", "no_external_dispatch"));
            contract.put("business_constraints", List.of("releases_local_reservation_only"));
            contract.put("boundary_note", "Local cancellation prior to external dispatch; not an external payment reversal.");
            return contract;
        }

        contract.put("compensation_operation_type", "EXTERNAL_REFUND_REVERSAL");
        contract.put("is_external_compensation", true);
        contract.put("supported", caps.supports_compensation());
        contract.put("required_authorization", "INDEPENDENT_AUTHORIZED_COMPENSATION_INTENT");
        contract.put("preconditions", List.of("provider_supports_compensation=true", "explicit_new_authorization"));
        contract.put("business_constraints", List.of("no_automatic_customer_charge", "forward_recovery_or_manual_review"));
        contract.put("boundary_note", caps.supports_compensation()
            ? "Requires independent compensation intent and authorization."
            : "Provider does not support refund reversal; use forward recovery (local finalization) or authorized manual handling.");
        return contract;
    }
}
