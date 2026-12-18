package dev.nexus.commerce;

import java.util.*;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
@ConditionalOnProperty(name="nexus.mode",havingValue="commerce",matchIfMissing=true)
class CommerceCases {
    private final JdbcTemplate db;
    private final Commerce commerce;
    private final RefundTransactions transactions;
    CommerceCases(JdbcTemplate db,Commerce commerce,RefundTransactions transactions) {
        this.db=db; this.commerce=commerce; this.transactions=transactions;
    }

    private static String str(Map<String,Object> row,String key) { return Objects.toString(row.get(key)); }
    private static void requireAgent(Identity.Actor actor) {
        if(!actor.transaction()) throw ApiError.denied();
    }
    private static void validateLink(String session,String run) {
        if(session==null || run==null || !session.matches("session-[a-f0-9]{32}") || !run.matches("run-[a-f0-9]{32}"))
            throw ApiError.bad("INVALID_CASE_RUN");
    }

    @Transactional
    public Map<String,Object> create(Identity.Actor actor,Api.QuoteForm form,String session,String run,String call) {
        requireAgent(actor);
        validateLink(session,run);
        commerce.order(actor,form.orderId());
        commerce.one("ORDER_NOT_FOUND","SELECT id FROM orders WHERE tenant=? AND id=? FOR UPDATE",
            actor.tenant(),form.orderId());
        if(!db.queryForList("""
            SELECT id FROM transaction_effects WHERE tenant=? AND order_id=?
            AND status IN ('PREPARED','EXECUTING','EXTERNAL_CONFIRMED','FINALIZING','FINALIZATION_PENDING','UNKNOWN','RECONCILIATION_REQUIRED','MANUAL_REVIEW_REQUIRED')
            """,actor.tenant(),form.orderId()).isEmpty()) throw ApiError.conflict("CASE_ORDER_EFFECT_ACTIVE");
        var quote=commerce.quote(actor,form);
        if(!quote.eligible()) throw ApiError.bad(quote.reasons().isEmpty()?"APPROVAL_REQUIRED":quote.reasons().getFirst());
        String fingerprint=commerce.fingerprint(actor.tenant(),actor.id(),1,quote);
        var active=db.queryForList("""
            SELECT c.id,p.fingerprint FROM after_sales_cases c
            JOIN proposals p ON p.tenant=c.tenant AND p.id=c.proposal_id
            JOIN approvals a ON a.tenant=p.tenant AND a.proposal_id=p.id
            WHERE c.tenant=? AND c.customer_id=? AND c.order_id=? AND p.item_id=?
              AND p.status IN ('PENDING','APPROVED') AND a.consumed_at IS NULL
              AND LEAST(p.expires_at,a.expires_at)>now()
            """,actor.tenant(),actor.id(),form.orderId(),quote.order_item_id());
        String id;
        if(active.isEmpty()) {
            var proposal=commerce.propose(actor,form,null);
            id="case-"+UUID.randomUUID();
            db.update("INSERT INTO after_sales_cases(tenant,id,customer_id,order_id,proposal_id) VALUES (?,?,?,?,?)",
                actor.tenant(),id,actor.id(),form.orderId(),proposal.get("id"));
        } else {
            var existing=active.getFirst();
            if(!fingerprint.equals(existing.get("fingerprint"))) throw ApiError.conflict("CASE_PROPOSAL_CHANGED");
            id=str(existing,"id");
        }
        recordRun(actor,id,session,run,call);
        return get(actor,id);
    }

    private void recordRun(Identity.Actor actor,String id,String session,String run,String call) {
        db.update("""
            INSERT INTO after_sales_case_runs(tenant,case_id,session_ref,run_ref,tool_call_ref)
            VALUES (?,?,?,?,?) ON CONFLICT (tenant,case_id,run_ref) DO NOTHING
            """,actor.tenant(),id,session,run,call!=null && call.matches("[A-Za-z0-9_.:-]{1,128}")?call:null);
    }

    Map<String,Object> link(Identity.Actor actor,String id,String session,String run) {
        requireAgent(actor);
        validateLink(session,run);
        get(actor,id);
        recordRun(actor,id,session,run,null);
        return Map.of("id",id,"session_ref",session,"run_ref",run);
    }

    Map<String,Object> intent(Identity.Actor actor,String id) {
        requireAgent(actor);
        var current=get(actor,id);
        if(!"AUTHORIZED".equals(current.get("status"))) throw ApiError.conflict("CASE_NOT_AUTHORIZED");
        return transactions.create(actor,str(current,"proposal_id"));
    }

    @Transactional(readOnly=true,isolation=org.springframework.transaction.annotation.Isolation.REPEATABLE_READ)
    public Map<String,Object> get(Identity.Actor actor,String id) {
        var row=commerce.one("CASE_NOT_FOUND","""
            SELECT c.id,c.customer_id,c.order_id,c.proposal_id,c.created_at,p.return_id,p.item_id,p.version,
                   p.amount_minor,p.currency,p.quantity,p.expires_at,p.status AS proposal_status,
                   p.evidence::text AS evidence_json,a.id AS approval_id,t.id AS intent_id,t.status AS intent_status,
                   e.id AS effect_id,e.status AS effect_status,e.certainty AS external_effect_certainty,
                   e.local_finalization_state,e.external_refund_id,e.error_code,
                   it.product_name AS item_name,r.reason,o.version AS order_version,o.status AS order_status,
                   EXISTS(SELECT 1 FROM transaction_effects x WHERE x.tenant=c.tenant AND x.order_id=c.order_id
                       AND x.status IN ('PREPARED','EXECUTING','EXTERNAL_CONFIRMED','FINALIZING','FINALIZATION_PENDING','UNKNOWN','RECONCILIATION_REQUIRED','MANUAL_REVIEW_REQUIRED')) AS order_effect_active
            FROM after_sales_cases c
            JOIN orders o ON o.tenant=c.tenant AND o.id=c.order_id AND o.customer_id=c.customer_id
            JOIN proposals p ON p.tenant=c.tenant AND p.id=c.proposal_id AND p.order_id=c.order_id
            JOIN order_items it ON it.tenant=p.tenant AND it.order_id=p.order_id AND it.id=p.item_id
            JOIN return_requests r ON r.tenant=p.tenant AND r.id=p.return_id
            JOIN approvals a ON a.tenant=p.tenant AND a.proposal_id=p.id
            LEFT JOIN business_intents t ON t.tenant=p.tenant AND t.proposal_id=p.id
            LEFT JOIN transaction_effects e ON e.tenant=t.tenant AND e.intent_id=t.id
            WHERE c.tenant=? AND c.customer_id=? AND c.id=?
            """,actor.tenant(),actor.id(),id);
        var approval=commerce.approval(actor,str(row,"approval_id"));
        row.put("approval_status",approval.get("status"));
        Object status=switch(str(row,"effect_status")) {
            case "COMMITTED" -> "REFUND_COMPLETED";
            case "PREPARED","EXECUTING" -> "EXECUTING";
            case "EXTERNAL_CONFIRMED","FINALIZING","FINALIZATION_PENDING" -> "FINALIZATION_PENDING";
            case "UNKNOWN","RECONCILIATION_REQUIRED","MANUAL_REVIEW_REQUIRED" -> "MANUAL_REVIEW_REQUIRED";
            case "FAILED","NO_EFFECT_CONFIRMED" -> "FAILED";
            default -> {
                if("CANCELLED".equals(row.get("intent_status"))) yield "CANCELLED";
                yield switch(str(approval,"status")) {
                    case "APPROVED" -> Boolean.TRUE.equals(approval.get("usable"))
                        ? (Boolean.TRUE.equals(row.get("order_effect_active"))?"MANUAL_REVIEW_REQUIRED":"AUTHORIZED")
                        : "PROPOSAL_CHANGED";
                    case "PENDING" -> Boolean.TRUE.equals(row.get("order_effect_active"))?"MANUAL_REVIEW_REQUIRED":"AWAITING_APPROVAL";
                    default -> approval.get("status");
                };
            }
        };
        row.put("status",status);
        row.put("executed","REFUND_COMPLETED".equals(status));
        return row;
    }

    List<Map<String,Object>> list(Identity.Actor actor) {
        return db.queryForList("""
            SELECT id FROM after_sales_cases WHERE tenant=? AND customer_id=? ORDER BY created_at DESC LIMIT 50
            """,actor.tenant(),actor.id()).stream().map(row->get(actor,str(row,"id"))).toList();
    }

    Map<String,Object> timeline(Identity.Actor actor,String id) {
        var row=get(actor,id);
        var runs=db.queryForList("""
            SELECT session_ref,run_ref,tool_call_ref,created_at FROM after_sales_case_runs
            WHERE tenant=? AND case_id=? ORDER BY created_at
            """,actor.tenant(),id);
        var approval=db.queryForMap("""
            SELECT id,status,actor_id,decided_at,approved_at,revoked_at,consumed_at
            FROM approvals WHERE tenant=? AND id=?
            """,actor.tenant(),row.get("approval_id"));
        var effects=db.queryForList("""
            SELECT effect_id,state,code,run_ref,tool_call_ref,execution_ref,trace_ref,created_at
            FROM effect_events WHERE tenant=? AND effect_id=? ORDER BY sequence
            """,actor.tenant(),row.get("effect_id"));
        return Map.of("case",row,"runs",runs,"approval",approval,"effects",effects);
    }
}
