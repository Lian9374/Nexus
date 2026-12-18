package dev.nexus.commerce;

import java.util.*;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

/**
 * Authoritative Cross-tool Intent Resolver, Conflict Detector, and Dynamic Replanning Guard
 * (P3.3.04 / P3.3.06 / P3.3.07 / P3.3.09 / P3.3.10).
 */
@Service
@ConditionalOnProperty(name = "nexus.mode", havingValue = "commerce", matchIfMissing = true)
class IntentResolver {
    private static final Logger LOG = LoggerFactory.getLogger(IntentResolver.class);

    record ResolveRequest(
        String toolName,
        String intentId,
        String proposalId,
        String orderId,
        String itemId,
        String sku,
        String returnLineId,
        Long amountMinor,
        String amountExpr,
        String currency,
        String sessionRef
    ) {}

    private final JdbcTemplate db;
    private final Commerce commerce;
    private final RefundTransactions transactions;
    private final ReconciliationEngine reconciliation;
    private final ToolOperationMapping mappings;

    IntentResolver(
        JdbcTemplate db,
        Commerce commerce,
        RefundTransactions transactions,
        ReconciliationEngine reconciliation,
        ToolOperationMapping mappings
    ) {
        this.db = db;
        this.commerce = commerce;
        this.transactions = transactions;
        this.reconciliation = reconciliation;
        this.mappings = mappings;
    }

    private static String s(Map<String, Object> row, String key) {
        return Objects.toString(row.get(key), "");
    }

    private static long n(Map<String, Object> row, String key) {
        return ((Number) row.get(key)).longValue();
    }

    /**
     * Resolve any trusted refund tool call or direct API request onto a CanonicalBusinessIdentity
     * and existing/new Business Intent, with deterministic conflict detection and authorization check.
     */
    Map<String, Object> resolve(Identity.Actor actor, ResolveRequest req, RefundTransactions.Audit audit) {
        ToolOperationMapping.Entry mapping = mappings.requireRefundMapping(
            req.toolName() == null || req.toolName().isBlank() ? "direct_api_refund" : req.toolName()
        );
        CanonicalBusinessIdentity.NormalizedAmount normalizedAmt = CanonicalBusinessIdentity.normalizeAmount(
            req.amountMinor(), req.amountExpr(), req.currency()
        );

        // 1. Resolve authoritative resource (order, item, return_line, payment)
        String orderId;
        String itemId;
        String returnId;

        if (req.intentId() != null && !req.intentId().isBlank()) {
            var intentRow = transactions.getIntent(actor, req.intentId().trim());
            orderId = s(intentRow, "order_id");
            itemId = s(intentRow, "item_id");
            returnId = s(intentRow, "return_id");
        } else if (req.proposalId() != null && !req.proposalId().isBlank()) {
            var prop = commerce.proposal(actor, req.proposalId().trim());
            orderId = s(prop, "order_id");
            itemId = s(prop, "item_id");
            returnId = s(prop, "return_id");
        } else if (req.returnLineId() != null && !req.returnLineId().isBlank()) {
            String normalizedRet = CanonicalBusinessIdentity.normalizeId(req.returnLineId(), "RETURN_LINE_ID");
            var retRow = commerce.returned(actor, normalizedRet);
            orderId = s(retRow, "order_id");
            itemId = s(retRow, "item_id");
            returnId = s(retRow, "id");
        } else if (req.orderId() != null && !req.orderId().isBlank()) {
            String normalizedOrder = CanonicalBusinessIdentity.normalizeId(req.orderId(), "ORDER_ID");
            commerce.order(actor, normalizedOrder);
            Map<String, Object> itemRow = resolveOrderItem(actor.tenant(), normalizedOrder, req.itemId(), req.sku());
            if (itemRow == null) {
                return recordAndReturn(actor.tenant(), mapping, "AMBIGUOUS_RESOURCE", "ITEM_AMBIGUOUS_OR_MISSING",
                    null, null, null, null, null, false, "CLARIFY_RESOURCE", req.sessionRef(), audit, false, false, null);
            }
            orderId = normalizedOrder;
            itemId = s(itemRow, "id");
            var returns = db.queryForList("""
                SELECT id FROM return_requests
                WHERE tenant=? AND order_id=? AND item_id=? AND status='ACCEPTED'
                ORDER BY created_at DESC, id
                """, actor.tenant(), orderId, itemId);
            if (returns.size() > 1) {
                return recordAndReturn(actor.tenant(), mapping, "AMBIGUOUS_RESOURCE", "MULTIPLE_RETURN_LINES",
                    null, null, null, null, null, false, "CLARIFY_RETURN_LINE", req.sessionRef(), audit, false, false, null);
            }
            if (returns.isEmpty()) {
                return recordAndReturn(actor.tenant(), mapping, "INVALID_OPERATION", "RETURN_NOT_ACCEPTED",
                    null, null, null, null, null, false, "NONE", req.sessionRef(), audit, false, false, null);
            }
            returnId = s(returns.getFirst(), "id");
        } else {
            return recordAndReturn(actor.tenant(), mapping, "AMBIGUOUS_RESOURCE", "MISSING_BUSINESS_REFERENCE",
                null, null, null, null, null, false, "CLARIFY_RESOURCE", req.sessionRef(), audit, false, false, null);
        }

        var paymentRow = commerce.one(
            "PAYMENT_REFERENCE_MISSING",
            "SELECT * FROM commerce_payment_refs WHERE tenant=? AND order_id=?",
            actor.tenant(), orderId
        );
        CanonicalBusinessIdentity canonical = CanonicalBusinessIdentity.forRefundReturnLine(
            actor.tenant(), orderId, itemId, returnId, s(paymentRow, "payment_id")
        );
        String identityFp = canonical.fingerprint();

        // 2. Look up existing intent/effect by Canonical Business Identity
        var existingRows = db.queryForList("""
            SELECT i.*, e.id AS effect_id, e.status AS effect_status, e.certainty AS effect_certainty,
                   e.external_refund_id, e.local_finalization_state, e.error_code AS effect_error
            FROM business_identity_registry r
            JOIN business_intents i ON i.tenant=r.tenant AND i.id=r.intent_id
            LEFT JOIN transaction_effects e ON e.tenant=i.tenant AND e.intent_id=i.id
            WHERE r.tenant=? AND r.identity_fingerprint=? AND r.status IN ('ACTIVE','TERMINAL')
            ORDER BY r.created_at DESC LIMIT 1
            """, actor.tenant(), identityFp);

        if (!existingRows.isEmpty()) {
            var existing = existingRows.getFirst();
            String intentId = s(existing, "id");
            String effectId = existing.get("effect_id") == null ? null : s(existing, "effect_id");
            String effStatus = existing.get("effect_status") == null ? null : s(existing, "effect_status");
            long existingAmt = n(existing, "amount_minor");
            String existingCur = s(existing, "currency");

            boolean crossTool = !"execute_refund".equals(mapping.tool_name());
            boolean crossSession = isCrossSession(actor.tenant(), intentId, req.sessionRef());

            // Conflict Detection: amount or currency changed for the SAME canonical obligation!
            if ((normalizedAmt.amountMinor() != null && normalizedAmt.amountMinor() != existingAmt)
                    || (normalizedAmt.currency() != null && !normalizedAmt.currency().equals(existingCur))) {
                String reason = effStatus != null && TransactionStateMachine.UNFINISHED_STATES.contains(effStatus)
                    ? "UNRESOLVED_REFUND_OBLIGATION" : "AMOUNT_OR_CURRENCY_CONFLICT";
                return recordAndReturn(actor.tenant(), mapping, "INTENT_CONFLICT", reason,
                    canonical, intentId, effectId, effStatus != null ? effStatus : s(existing, "status"),
                    existing, false, "RECONCILE_OR_CLARIFY", req.sessionRef(), audit, crossTool, crossSession, null);
            }

            if (effStatus != null) {
                if ("COMMITTED".equals(effStatus)) {
                    return recordAndReturn(actor.tenant(), mapping, "EXISTING_INTENT", "ALREADY_COMMITTED",
                        canonical, intentId, effectId, "COMMITTED", existing, false,
                        "RETURN_EXISTING_RESULT", req.sessionRef(), audit, crossTool, crossSession, Boolean.TRUE);
                }
                if (Set.of("UNKNOWN", "RECONCILIATION_REQUIRED", "EXECUTING").contains(effStatus)) {
                    return recordAndReturn(actor.tenant(), mapping, "UNRESOLVED_EXISTING_EFFECT", "UNRESOLVED_REFUND_OBLIGATION",
                        canonical, intentId, effectId, effStatus, existing, false,
                        "RECONCILE", req.sessionRef(), audit, crossTool, crossSession, Boolean.TRUE);
                }
                if (TransactionStateMachine.LOCAL_FINALIZATION_ELIGIBLE_STATES.contains(effStatus)) {
                    return recordAndReturn(actor.tenant(), mapping, "EXISTING_INTENT", "LOCAL_FINALIZATION_PENDING",
                        canonical, intentId, effectId, effStatus, existing, false,
                        "FINALIZE_LOCAL", req.sessionRef(), audit, crossTool, crossSession, Boolean.TRUE);
                }
                if ("MANUAL_REVIEW_REQUIRED".equals(effStatus)) {
                    return recordAndReturn(actor.tenant(), mapping, "UNRESOLVED_EXISTING_EFFECT", "MANUAL_REVIEW_REQUIRED",
                        canonical, intentId, effectId, effStatus, existing, false,
                        "HUMAN_REVIEW", req.sessionRef(), audit, crossTool, crossSession, Boolean.TRUE);
                }
                if ("PREPARED".equals(effStatus)) {
                    return recordAndReturn(actor.tenant(), mapping, "EXISTING_INTENT", "PREPARED_READY",
                        canonical, intentId, effectId, "PREPARED", existing, true,
                        "EXECUTE", req.sessionRef(), audit, crossTool, crossSession, Boolean.FALSE);
                }
            }

            // Existing intent with no effect yet: verify authorization state independently!
            String authError = transactions.checkWriteAuthorizationError(actor.tenant(), existing);
            if (authError == null && "AUTHORIZED".equals(existing.get("status"))) {
                return recordAndReturn(actor.tenant(), mapping, "EXISTING_INTENT", "AUTHORIZED_READY",
                    canonical, intentId, null, "AUTHORIZED", existing, true,
                    "EXECUTE", req.sessionRef(), audit, crossTool, crossSession, Boolean.FALSE);
            }
            return recordAndReturn(actor.tenant(), mapping, "APPROVAL_REQUIRED",
                authError != null ? authError : "APPROVAL_REQUIRED",
                canonical, intentId, null, s(existing, "status"), existing, false,
                "REQUEST_APPROVAL", req.sessionRef(), audit, crossTool, crossSession, Boolean.FALSE);
        }

        // 3. No existing intent for this canonical obligation -> check for an approved, valid proposal
        var approvedProposals = db.queryForList("""
            SELECT p.id, p.amount_minor, p.currency FROM proposals p
            JOIN approvals a ON a.tenant=p.tenant AND a.proposal_id=p.id
            WHERE p.tenant=? AND p.order_id=? AND p.item_id=? AND p.return_id=?
              AND p.status='APPROVED' AND a.status='APPROVED' AND a.consumed_at IS NULL
              AND LEAST(p.expires_at, a.expires_at) > now()
            ORDER BY p.version DESC LIMIT 1
            """, actor.tenant(), orderId, itemId, returnId);

        if (approvedProposals.isEmpty()) {
            return recordAndReturn(actor.tenant(), mapping, "APPROVAL_REQUIRED", "NO_VALID_APPROVAL_FOR_OBLIGATION",
                canonical, null, null, "APPROVAL_REQUIRED", null, false,
                "REQUEST_APPROVAL", req.sessionRef(), audit, false, false, Boolean.FALSE);
        }

        var prop = approvedProposals.getFirst();
        if ((normalizedAmt.amountMinor() != null && normalizedAmt.amountMinor() != n(prop, "amount_minor"))
                || (normalizedAmt.currency() != null && !normalizedAmt.currency().equals(s(prop, "currency")))) {
            return recordAndReturn(actor.tenant(), mapping, "INTENT_CONFLICT", "AMOUNT_MISMATCH_WITH_APPROVAL",
                canonical, null, null, "INTENT_CONFLICT", null, false,
                "REPROPOSE_AND_APPROVE", req.sessionRef(), audit, false, false, Boolean.FALSE);
        }

        if (!actor.transaction()) {
            return recordAndReturn(actor.tenant(), mapping, "APPROVAL_REQUIRED", "TRANSACTION_SERVICE_ROLE_REQUIRED",
                canonical, null, null, "AUTHORIZED_PROPOSAL_ONLY", null, false,
                "CREATE_INTENT_VIA_TRANSACTION_SERVICE", req.sessionRef(), audit, false, false, Boolean.FALSE);
        }

        var created = transactions.create(actor, s(prop, "id"));
        return recordAndReturn(actor.tenant(), mapping, "NEW_AUTHORIZED_INTENT", "CREATED_FROM_APPROVED_PROPOSAL",
            canonical, s(created, "id"), null, "AUTHORIZED", created, true,
            "EXECUTE", req.sessionRef(), audit, false, false, Boolean.FALSE);
    }

    /**
     * Unified Dynamic Replanning Guard entry for cross-tool refund calls (refund_order_item, refund_return_line).
     * Routes deterministically to existing result, P3.2 Reconciliation, Local Finalization, or Execute.
     */
    Map<String, Object> executeViaTool(Identity.Actor actor, ResolveRequest req, RefundTransactions.Audit audit) {
        if (!actor.transaction()) throw ApiError.denied();
        Map<String, Object> resolution = resolve(actor, req, audit);
        String resType = Objects.toString(resolution.get("resolution_type"));
        String nextAction = Objects.toString(resolution.get("allowed_next_action"));
        String intentId = resolution.get("intent_id") == null ? null : Objects.toString(resolution.get("intent_id"));
        String effectId = resolution.get("effect_id") == null ? null : Objects.toString(resolution.get("effect_id"));

        if ("RETURN_EXISTING_RESULT".equals(nextAction) && effectId != null) {
            var existing = transactions.effect(actor, effectId);
            Map<String, Object> out = new LinkedHashMap<>(resolution);
            out.putAll(existing);
            out.put("duplicate_execution_prevented", true);
            out.put("new_external_write_allowed", false);
            return out;
        }

        if ("RECONCILE".equals(nextAction) && effectId != null) {
            transactions.recordEvent(actor.tenant(), effectId, "CROSS_TOOL_REPLAN_INTERCEPTED", req.toolName(),
                audit, null, null, null, null, "UNKNOWN", "RECONCILE_FROM_REPLAN");
            Map<String, Object> reconciled = reconciliation.reconcile(actor, effectId, audit);
            Map<String, Object> out = new LinkedHashMap<>(resolution);
            out.put("reconciliation", reconciled);
            out.put("business_status", reconciled.get("business_status"));
            out.put("status", reconciled.get("business_status"));
            out.put("external_refund_id", reconciled.get("external_refund_id"));
            out.put("external_effect_certainty", reconciled.get("external_effect_certainty"));
            out.put("recovery_action", reconciled.get("recovery_action"));
            out.put("duplicate_execution_prevented", true);
            out.put("retry_allowed", false);
            return out;
        }

        if ("FINALIZE_LOCAL".equals(nextAction) && effectId != null) {
            Map<String, Object> finalized = transactions.finalizeLocalWithFallback(actor, effectId, audit, true);
            Map<String, Object> out = new LinkedHashMap<>(resolution);
            out.putAll(finalized);
            out.put("duplicate_execution_prevented", true);
            return out;
        }

        if ("EXECUTE".equals(nextAction) && intentId != null
                && Set.of("EXISTING_INTENT", "NEW_AUTHORIZED_INTENT").contains(resType)) {
            Map<String, Object> executed = transactions.execute(actor, intentId, audit);
            Map<String, Object> out = new LinkedHashMap<>(resolution);
            out.putAll(executed);
            out.put("business_status", executed.get("status"));
            return out;
        }

        return resolution;
    }

    private Map<String, Object> resolveOrderItem(String tenant, String orderId, String itemId, String sku) {
        if (itemId != null && !itemId.isBlank()) {
            String normItem = CanonicalBusinessIdentity.normalizeId(itemId, "ITEM_ID");
            var rows = db.queryForList(
                "SELECT * FROM order_items WHERE tenant=? AND order_id=? AND id=?",
                tenant, orderId, normItem
            );
            return rows.isEmpty() ? null : rows.getFirst();
        }
        if (sku != null && !sku.isBlank()) {
            String normSku = CanonicalBusinessIdentity.normalizeSku(sku);
            var rows = db.queryForList(
                "SELECT * FROM order_items WHERE tenant=? AND order_id=? AND product_id=?",
                tenant, orderId, normSku
            );
            return rows.isEmpty() ? null : rows.getFirst();
        }
        var items = db.queryForList("SELECT * FROM order_items WHERE tenant=? AND order_id=?", tenant, orderId);
        return items.size() == 1 ? items.getFirst() : null;
    }

    private boolean isCrossSession(String tenant, String intentId, String sessionRef) {
        if (sessionRef == null || sessionRef.isBlank()) return false;
        var prior = db.queryForList("""
            SELECT DISTINCT session_ref FROM intent_resolution_events
            WHERE tenant=? AND intent_id=? AND session_ref IS NOT NULL
            """, tenant, intentId);
        if (prior.isEmpty()) return false;
        return prior.stream().noneMatch(r -> sessionRef.equals(r.get("session_ref")));
    }

    private Map<String, Object> recordAndReturn(
        String tenant,
        ToolOperationMapping.Entry mapping,
        String resolutionType,
        String reasonCode,
        CanonicalBusinessIdentity canonical,
        String intentId,
        String effectId,
        String businessStatus,
        Map<String, Object> existingRow,
        boolean newWriteAllowed,
        String allowedNextAction,
        String sessionRef,
        RefundTransactions.Audit audit,
        boolean crossTool,
        boolean crossSession,
        Boolean duplicatePrevented
    ) {
        RefundTransactions.Audit a = audit == null ? RefundTransactions.Audit.empty() : audit;
        db.update("""
            INSERT INTO intent_resolution_events(
                tenant, tool_name, mapping_version, resolution_type, conflict_reason,
                canonical_identity, intent_id, effect_id, session_ref, run_ref, tool_call_ref,
                cross_tool, cross_session
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            tenant, mapping.tool_name(), mapping.mapping_version(), resolutionType, reasonCode,
            canonical == null ? null : canonical.serialize(), intentId, effectId,
            sessionRef, a.run(), a.call(), crossTool, crossSession);

        LOG.info("transaction.intent.resolution tool={} type={} reason={} intent={} effect={} cross_tool={} cross_session={}",
            mapping.tool_name(), resolutionType, reasonCode, intentId, effectId, crossTool, crossSession);

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("resolution_type", resolutionType);
        out.put("reason_code", reasonCode);
        out.put("tool_name", mapping.tool_name());
        out.put("mapping_version", mapping.mapping_version());
        out.put("operation_type", mapping.operation_type());
        if (canonical != null) {
            out.put("canonical_identity", canonical.toMap());
        }
        out.put("intent_id", intentId);
        out.put("effect_id", effectId);
        out.put("business_status", businessStatus);
        out.put("status", businessStatus);
        if (existingRow != null) {
            out.put("amount_minor", existingRow.get("amount_minor"));
            out.put("currency", existingRow.get("currency"));
            out.put("external_refund_id", existingRow.get("external_refund_id"));
            out.put("external_effect_certainty", existingRow.get("effect_certainty"));
        }
        out.put("allowed_next_action", allowedNextAction);
        out.put("new_external_write_allowed", newWriteAllowed);
        out.put("requires_reconciliation", "RECONCILE".equals(allowedNextAction) || "RECONCILE_OR_CLARIFY".equals(allowedNextAction));
        out.put("retry_allowed", false);
        if (duplicatePrevented != null) {
            out.put("duplicate_execution_prevented", duplicatePrevented);
        }
        return out;
    }
}
