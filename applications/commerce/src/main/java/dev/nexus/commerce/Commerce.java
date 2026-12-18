package dev.nexus.commerce;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.sql.Timestamp;
import java.time.*;
import java.time.temporal.ChronoUnit;
import java.util.*;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.core.JsonProcessingException;
import static dev.nexus.commerce.Identity.Role.*;

@Service
@ConditionalOnProperty(name="nexus.mode",havingValue="commerce",matchIfMissing=true)
class Commerce {
    private final JdbcTemplate db;
    private final PolicyRetrievalPort policies;
    private final ObjectMapper json;
    Commerce(JdbcTemplate db,PolicyRetrievalPort policies,ObjectMapper json) {
        this.db=db; this.policies=policies; this.json=json;
    }

    Map<String,Object> one(String error,String sql,Object... args) {
        return db.queryForList(sql,args).stream().findFirst().orElseThrow(()->ApiError.missing(error));
    }
    private static long number(Map<String,Object> row,String key) { return ((Number)row.get(key)).longValue(); }
    private static String str(Map<String,Object> row,String key) { return Objects.toString(row.get(key)); }
    private static Instant instant(Map<String,Object> row,String key) { return ((Timestamp)row.get(key)).toInstant(); }
    private static boolean staff(Identity.Actor a) { return a.role()==ADMIN || a.role()==SUPPORT_AGENT; }

    Map<String,Object> order(Identity.Actor a,String id) {
        var order=one("ORDER_NOT_FOUND","SELECT * FROM orders WHERE tenant=? AND id=?",a.tenant(),id);
        owner(a,str(order,"customer_id"));
        return order;
    }
    private void owner(Identity.Actor a,String customer) {
        if(!staff(a) && !customer.equals(a.id())) throw ApiError.denied();
        if(!staff(a)) {
            var row=one("ACCESS_DENIED","SELECT status FROM customers WHERE tenant=? AND id=?",a.tenant(),customer);
            if(!"ACTIVE".equals(row.get("status"))) throw ApiError.denied();
        }
    }
    List<Map<String,Object>> orders(Identity.Actor a) {
        if(!staff(a)) owner(a,a.id());
        return db.queryForList("""
            SELECT * FROM orders WHERE tenant=? AND (? OR customer_id=?)
            ORDER BY purchased_at DESC,id LIMIT 100
            """,a.tenant(),staff(a),a.id());
    }
    List<Map<String,Object>> items(Identity.Actor a,String id) {
        order(a,id);
        return db.queryForList("SELECT *,refundable_minor-refunded_minor-reserved_minor AS remaining_minor FROM order_items WHERE tenant=? AND order_id=? ORDER BY id",a.tenant(),id);
    }
    List<Map<String,Object>> history(Identity.Actor a,String id) {
        var order=order(a,id);
        var records=db.queryForList("SELECT * FROM refund_history WHERE tenant=? AND order_id=? ORDER BY created_at,id",a.tenant(),id);
        long refunded=orderRefunded(a.tenant(),id);
        long reserved=orderReserved(a.tenant(),id);
        return List.of(Map.of("payments",records,"refunded_minor",refunded,"reserved_minor",reserved,
            "remaining_minor",number(order,"total_minor")-refunded-reserved,"currency",order.get("currency")));
    }
    private long orderRefunded(String tenant,String id) {
        Long result=db.queryForObject("SELECT COALESCE(SUM(refunded_minor),0)::bigint FROM order_items WHERE tenant=? AND order_id=?",Long.class,tenant,id);
        return Objects.requireNonNull(result);
    }
    private long orderReserved(String tenant,String id) {
        Long result=db.queryForObject("SELECT COALESCE(SUM(reserved_minor),0)::bigint FROM order_items WHERE tenant=? AND order_id=?",Long.class,tenant,id);
        return Objects.requireNonNull(result);
    }
    List<Map<String,Object>> returns(Identity.Actor a,String id) {
        order(a,id);
        return db.queryForList("""
            SELECT r.*,w.id AS warehouse_receipt_id FROM return_requests r LEFT JOIN warehouse_receipts w
            ON w.tenant=r.tenant AND w.return_id=r.id WHERE r.tenant=? AND r.order_id=? ORDER BY r.created_at DESC,r.id
            """,a.tenant(),id);
    }
    Map<String,Object> returned(Identity.Actor a,String id) {
        var r=one("RETURN_NOT_FOUND","""
            SELECT r.*,w.id AS warehouse_receipt_id FROM return_requests r LEFT JOIN warehouse_receipts w
            ON w.tenant=r.tenant AND w.return_id=r.id WHERE r.tenant=? AND r.id=?
            """,a.tenant(),id);
        order(a,str(r,"order_id"));
        return r;
    }
    Map<String,Object> receipt(Identity.Actor a,String id) {
        var w=one("RECEIPT_NOT_FOUND","SELECT * FROM warehouse_receipts WHERE tenant=? AND id=?",a.tenant(),id);
        returned(a,str(w,"return_id"));
        return w;
    }

    @Transactional
    public Map<String,Object> createReturn(Identity.Actor a,String orderId,Api.ReturnForm form) {
        interactive(a);
        var order=one("ORDER_NOT_FOUND","SELECT * FROM orders WHERE tenant=? AND id=? FOR UPDATE",a.tenant(),orderId);
        owner(a,str(order,"customer_id"));
        if(!Set.of("PAID","PARTIALLY_REFUNDED").contains(str(order,"payment_status"))
                || "CANCELLED".equals(order.get("status")))
            throw ApiError.bad("INVALID_ORDER_STATE");
        var item=item(a,orderId,form.sku(),null);
        String itemId=str(item,"id");
        if(form.quantity()<=0 || form.quantity()>number(item,"quantity"))
            throw ApiError.bad("INVALID_RETURN_QUANTITY");
        if(!db.queryForList("""
            SELECT id FROM return_requests WHERE tenant=? AND order_id=? AND item_id=?
            AND status NOT IN ('ACCEPTED','REJECTED')
            """,a.tenant(),orderId,itemId).isEmpty())
            throw ApiError.conflict("RETURN_ALREADY_OPEN");
        Long accepted=db.queryForObject("""
            SELECT COALESCE(SUM(w.accepted_quantity),0) FROM return_requests r
            JOIN warehouse_receipts w ON w.tenant=r.tenant AND w.return_id=r.id
            WHERE r.tenant=? AND r.order_id=? AND r.item_id=? AND r.status='ACCEPTED'
            """,Long.class,a.tenant(),orderId,itemId);
        if(form.quantity()>number(item,"quantity")-Objects.requireNonNull(accepted))
            throw ApiError.bad("INVALID_RETURN_QUANTITY");
        String id="RET-"+UUID.randomUUID();
        db.update("INSERT INTO return_requests VALUES (?,?,?,?,?,?,now(),'REQUESTED',1)",
            a.tenant(),id,orderId,itemId,form.quantity(),form.reason());
        return returned(a,id);
    }

    @Transactional
    public Map<String,Object> transition(Identity.Actor a,String id,String next,long version,Integer accepted) {
        Identity.requireRole(a,ADMIN);
        var r=one("RETURN_NOT_FOUND","SELECT * FROM return_requests WHERE tenant=? AND id=? FOR UPDATE",a.tenant(),id);
        String previous=str(r,"status");
        if(number(r,"version")!=version || !RefundRules.allowsTransition(previous,next))
            throw ApiError.conflict("INVALID_RETURN_TRANSITION");
        db.update("UPDATE return_requests SET status=?,version=version+1 WHERE tenant=? AND id=?",next,a.tenant(),id);
        if("ACCEPTED".equals(next) || "REJECTED".equals(next)) {
            long quantity=number(r,"quantity");
            int valid=accepted==null?0:accepted;
            if(valid<0 || valid>quantity || ("ACCEPTED".equals(next)!=(valid>0)))
                throw ApiError.bad("INVALID_RETURN_QUANTITY");
            db.update("""
                INSERT INTO warehouse_receipts VALUES (?,?,?,?,?,?,now(),?)
                ON CONFLICT (tenant,return_id) DO UPDATE SET status=excluded.status,
                received_quantity=excluded.received_quantity,accepted_quantity=excluded.accepted_quantity,
                inspected_at=excluded.inspected_at,evidence=excluded.evidence
                """,a.tenant(),UUID.randomUUID().toString(),id,next,quantity,valid,"fixture:admin-inspection");
        }
        return returned(a,id);
    }

    private Map<String,Object> item(Identity.Actor a,String id,String sku,String itemId) {
        return one("ITEM_NOT_FOUND","""
            SELECT * FROM order_items WHERE tenant=? AND order_id=? AND
            ((CAST(? AS text) IS NOT NULL AND id=?) OR (CAST(? AS text) IS NULL AND product_id=?))
            """,a.tenant(),id,itemId,itemId,itemId,sku);
    }
    private String selectedReturn(Identity.Actor a,String id,String item) {
        return db.queryForList("""
            SELECT id FROM return_requests WHERE tenant=? AND order_id=? AND item_id=?
            ORDER BY created_at DESC,id LIMIT 1
            """,a.tenant(),id,item).stream().findFirst().map(r->str(r,"id")).orElse(null);
    }
    Map<String,Object> policy(Identity.Actor a,String orderId,String sku) {
        var order=order(a,orderId);
        var item=item(a,orderId,sku,null);
        String ret=selectedReturn(a,orderId,str(item,"id"));
        Instant at=ret==null?instant(order,"purchased_at"):instant(returned(a,ret),"created_at");
        return policies.find(a.tenant(),str(item,"category"),at)
            .orElseThrow(()->ApiError.missing("POLICY_EVIDENCE_MISSING"));
    }
    void createPolicy(Identity.Actor a,Api.PolicyForm body) {
        Identity.requireRole(a,ADMIN);
        if(body.effectiveTo()!=null && !body.effectiveTo().isAfter(body.effectiveFrom()))
            throw ApiError.bad("INVALID_POLICY_DATES");
        db.update("INSERT INTO policies VALUES (?,?,?,?,?,?,?,?,?,?,?,'ACTIVE')",a.tenant(),body.id(),
            body.version(),body.category(),Timestamp.from(body.effectiveFrom()),
            body.effectiveTo()==null?null:Timestamp.from(body.effectiveTo()),body.content(),
            body.returnDays(),body.partialAllowed(),body.capMinor(),body.sourceRef());
    }

    record Quote(boolean eligible,String order_id,String order_item_id,String return_id,int quantity,
                 String currency,long refund_amount_minor,String policy_version,String calculation_version,
                 List<String> evidence,List<String> reasons,boolean executed_refund) {}

    @Transactional(readOnly=true,isolation=Isolation.REPEATABLE_READ)
    public Quote quote(Identity.Actor a,Api.QuoteForm input) {
        var order=order(a,input.orderId());
        var item=item(a,input.orderId(),input.sku(),input.itemId());
        String itemId=str(item,"id");
        String ret=input.returnId()==null?selectedReturn(a,input.orderId(),itemId):input.returnId();
        List<String> reasons=new ArrayList<>();
        List<String> proof=new ArrayList<>(List.of("order:"+input.orderId()+":v"+number(order,"version")));
        if(!Set.of("PAID","PARTIALLY_REFUNDED").contains(str(order,"payment_status")) || "CANCELLED".equals(order.get("status")))
            reasons.add("INVALID_ORDER_STATE");
        int accepted=0;
        Instant at=instant(order,"purchased_at");
        if(ret==null) reasons.add("WAREHOUSE_INSPECTION_PENDING");
        else {
            var r=returned(a,ret);
            if(!input.orderId().equals(r.get("order_id")) || !itemId.equals(r.get("item_id")))
                throw ApiError.bad("RETURN_ITEM_MISMATCH");
            at=instant(r,"created_at");
            proof.add("return:"+ret+":v"+number(r,"version"));
            if("REJECTED".equals(r.get("status"))) reasons.add("WAREHOUSE_INSPECTION_REJECTED");
            else if(!"ACCEPTED".equals(r.get("status")) || r.get("warehouse_receipt_id")==null)
                reasons.add("WAREHOUSE_INSPECTION_PENDING");
            else {
                var w=receipt(a,str(r,"warehouse_receipt_id"));
                if(!"ACCEPTED".equals(w.get("status"))) reasons.add("WAREHOUSE_INSPECTION_PENDING");
                else {
                    accepted=(int)Math.min(number(w,"accepted_quantity"),number(r,"quantity"));
                    proof.add("receipt:"+w.get("id")+":"+w.get("evidence"));
                }
            }
        }
        int quantity=input.quantity()==null?accepted:input.quantity();
        if(quantity<0 || quantity>number(item,"quantity") || (accepted>0 && (quantity==0 || quantity>accepted)))
            reasons.add("INVALID_RETURN_QUANTITY");
        var policy=policies.find(a.tenant(),str(item,"category"),at).orElse(null);
        long amount=0;
        String version=null;
        if(policy==null) reasons.add("POLICY_EVIDENCE_MISSING");
        else {
            version=str(policy,"version");
            proof.add("policy:"+version+":"+policy.get("source_ref"));
            if(at.isAfter(instant(order,"purchased_at").plus(number(policy,"return_days"),ChronoUnit.DAYS))
                || (!Boolean.TRUE.equals(policy.get("partial_allowed")) && quantity!=number(item,"quantity")))
                reasons.add("POLICY_NOT_APPLICABLE");
            if(reasons.isEmpty() && quantity>0) {
                long line=number(item,"refundable_minor")-number(item,"refunded_minor")-number(item,"reserved_minor");
                long total=number(order,"total_minor")-orderRefunded(a.tenant(),input.orderId())-orderReserved(a.tenant(),input.orderId());
                long gross=RefundRules.prorate(number(item,"paid_minor"),quantity,(int)number(item,"quantity"));
                amount=Math.min(Math.min(gross,number(policy,"cap_minor")),Math.min(line,total));
                if(amount<=0) { amount=0; reasons.add("REFUND_AMOUNT_EXCEEDED"); }
            }
        }
        boolean eligible=reasons.isEmpty() && amount>0;
        return new Quote(eligible,input.orderId(),itemId,ret,quantity,str(order,"currency"),
                         eligible?amount:0,version,"v1-floor",List.copyOf(proof),List.copyOf(reasons),false);
    }

    private String json(Object value) {
        try { return json.writeValueAsString(value); }
        catch(JsonProcessingException failure) { throw new IllegalStateException("Cannot encode proposal",failure); }
    }
    String fingerprint(String tenant,String customer,long version,Quote quote) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(
                json(List.of(tenant,customer,version,quote)).getBytes(StandardCharsets.UTF_8)));
        } catch(NoSuchAlgorithmException failure) { throw new IllegalStateException(failure); }
    }
    private static void interactive(Identity.Actor a) { Identity.requireRole(a,CUSTOMER,SUPPORT_AGENT,ADMIN); }

    @Transactional(isolation=Isolation.REPEATABLE_READ)
    public Map<String,Object> propose(Identity.Actor a,Api.QuoteForm input,String predecessor) {
        if(!a.transaction()) interactive(a);
        long version=1;
        if(predecessor!=null) {
            interactive(a);
            var old=lockedProposal(a,predecessor);
            ensureNotDispatched(a.tenant(),predecessor);
            if(!input.orderId().equals(old.get("order_id")) || "SUPERSEDED".equals(old.get("status")))
                throw ApiError.conflict("PROPOSAL_CHANGED");
            version=number(old,"version")+1;
            db.update("UPDATE proposals SET status='SUPERSEDED' WHERE tenant=? AND id=?",a.tenant(),predecessor);
            db.update("UPDATE approvals SET status='REVOKED',revoked_at=now() WHERE tenant=? AND proposal_id=?",a.tenant(),predecessor);
        }
        Quote quote=quote(a,input);
        if(!quote.eligible()) throw ApiError.bad(quote.reasons().isEmpty()?"APPROVAL_REQUIRED":quote.reasons().getFirst());
        String customer=str(order(a,input.orderId()),"customer_id");
        String id=UUID.randomUUID().toString(), approval=UUID.randomUUID().toString();
        Timestamp expiry=Timestamp.from(Instant.now().plus(15,ChronoUnit.MINUTES));
        db.update("""
            INSERT INTO proposals VALUES (?,?,?,?,?,?,?,?,?,?,?,CAST(? AS jsonb),?,'PENDING',?,?)
            """,a.tenant(),id,customer,quote.order_id(),quote.return_id(),quote.order_item_id(),quote.quantity(),
            quote.refund_amount_minor(),quote.currency(),quote.policy_version(),quote.calculation_version(),
            json(quote.evidence()),fingerprint(a.tenant(),customer,version,quote),expiry,version);
        db.update("INSERT INTO approvals(tenant,id,proposal_id,status,expires_at) VALUES (?,?,?,'PENDING',?)",
            a.tenant(),approval,id,expiry);
        return proposal(a,id);
    }
    Map<String,Object> lockedProposal(Identity.Actor a,String id) {
        var p=one("PROPOSAL_NOT_FOUND","SELECT * FROM proposals WHERE tenant=? AND id=? FOR UPDATE",a.tenant(),id);
        owner(a,str(p,"customer_id"));
        return p;
    }
    Map<String,Object> proposal(Identity.Actor a,String id) {
        var p=one("PROPOSAL_NOT_FOUND","""
            SELECT p.*,p.evidence::text AS evidence_json,a.id AS approval_id
            FROM proposals p JOIN approvals a ON p.tenant=a.tenant AND p.id=a.proposal_id
            WHERE p.tenant=? AND p.id=?
            """,a.tenant(),id);
        owner(a,str(p,"customer_id"));
        p.remove("evidence");
        if(Instant.now().isAfter(instant(p,"expires_at")) && Set.of("PENDING","APPROVED").contains(str(p,"status")))
            p.put("status","EXPIRED");
        return p;
    }
    Map<String,Object> approval(Identity.Actor a,String id) {
        var r=one("APPROVAL_NOT_FOUND","SELECT * FROM approvals WHERE tenant=? AND id=?",a.tenant(),id);
        var p=proposal(a,str(r,"proposal_id"));
        if((Instant.now().isAfter(instant(r,"expires_at")) || "EXPIRED".equals(p.get("status")))
            && Set.of("PENDING","APPROVED").contains(str(r,"status"))) r.put("status","EXPIRED");
        boolean usable=false;
        if("APPROVED".equals(r.get("status")) && r.get("consumed_at")==null) {
            Quote q=quote(a,new Api.QuoteForm(str(p,"order_id"),null,str(p,"item_id"),
                str(p,"return_id"),(int)number(p,"quantity")));
            usable=q.eligible() && fingerprint(a.tenant(),str(p,"customer_id"),number(p,"version"),q)
                .equals(r.get("approved_fingerprint"));
            if(!usable) r.put("validity_code","PROPOSAL_CHANGED");
        }
        r.put("usable",usable);
        return r;
    }
    @Transactional(isolation=Isolation.REPEATABLE_READ)
    public Map<String,Object> decide(Identity.Actor a,String id,String decision) {
        Identity.requireRole(a,CUSTOMER,ADMIN);
        var initial=approval(a,id);
        var p=lockedProposal(a,str(initial,"proposal_id"));
        ensureNotDispatched(a.tenant(),str(p,"id"));
        var row=one("APPROVAL_NOT_FOUND","SELECT * FROM approvals WHERE tenant=? AND id=? FOR UPDATE",a.tenant(),id);
        if("REVOKED".equals(row.get("status")) || "SUPERSEDED".equals(p.get("status"))) throw ApiError.conflict("APPROVAL_REVOKED");
        if(!Instant.now().isBefore(instant(row,"expires_at"))) throw ApiError.conflict("APPROVAL_EXPIRED");
        String expected="REVOKED".equals(decision)?"APPROVED":"PENDING";
        if(!expected.equals(row.get("status"))) throw ApiError.conflict("APPROVAL_REQUIRED");
        if("APPROVED".equals(decision)) {
            Quote q=quote(a,new Api.QuoteForm(str(p,"order_id"),null,str(p,"item_id"),str(p,"return_id"),(int)number(p,"quantity")));
            if(!q.eligible() || !fingerprint(a.tenant(),str(p,"customer_id"),number(p,"version"),q).equals(p.get("fingerprint")))
                throw ApiError.conflict("PROPOSAL_CHANGED");
            db.update("UPDATE approvals SET approved_at=now(),approved_amount=?,approved_fingerprint=? WHERE tenant=? AND id=?",
                q.refund_amount_minor(),p.get("fingerprint"),a.tenant(),id);
        }
        if("REVOKED".equals(decision))
            db.update("UPDATE approvals SET revoked_at=now() WHERE tenant=? AND id=?",a.tenant(),id);
        db.update("UPDATE approvals SET status=?,actor_id=?,decided_at=now() WHERE tenant=? AND id=?",decision,a.id(),a.tenant(),id);
        db.update("UPDATE proposals SET status=? WHERE tenant=? AND id=?",decision,a.tenant(),p.get("id"));
        return approval(a,id);
    }

    private void ensureNotDispatched(String tenant,String proposal) {
        if(!db.queryForList("""
            SELECT 1 FROM business_intents i JOIN transaction_effects e ON e.tenant=i.tenant AND e.intent_id=i.id
            WHERE i.tenant=? AND i.proposal_id=? AND e.status IN (
                'EXECUTING','EXTERNAL_CONFIRMED','FINALIZING','FINALIZATION_PENDING','UNKNOWN','RECONCILIATION_REQUIRED','MANUAL_REVIEW_REQUIRED','COMMITTED'
            )
            """,tenant,proposal).isEmpty()) throw ApiError.conflict("APPROVAL_EXECUTION_STARTED");
    }
}
