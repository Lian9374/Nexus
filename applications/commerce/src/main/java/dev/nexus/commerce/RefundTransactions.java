package dev.nexus.commerce;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.*;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.dao.DataAccessException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionException;
import org.springframework.transaction.support.TransactionTemplate;

@Service
@ConditionalOnProperty(name="nexus.mode",havingValue="commerce",matchIfMissing=true)
class RefundTransactions {
    private static final Logger LOG=LoggerFactory.getLogger(RefundTransactions.class);
    record Audit(String run,String call,String execution,String trace) {}
    record Claim(String tenant,String intent,String effect,String order,String payment,String merchant,
                 String key,long amount,String currency) {}
    record Admission(Claim claim,Map<String,Object> replay) {}

    private final JdbcTemplate db;
    private final Commerce commerce;
    private final SandboxRefundClient sandbox;
    private final TransactionTemplate tx;
    RefundTransactions(JdbcTemplate db,Commerce commerce,SandboxRefundClient sandbox,PlatformTransactionManager manager) {
        this.db=db; this.commerce=commerce; this.sandbox=sandbox; this.tx=new TransactionTemplate(manager);
    }
    private static String id(String type) { return type+"-"+UUID.randomUUID(); }
    private static String s(Map<String,Object> r,String key) { return Objects.toString(r.get(key)); }
    private static long n(Map<String,Object> r,String key) { return ((Number)r.get(key)).longValue(); }
    private static boolean expired(Map<String,Object> r) {
        return !((Timestamp)r.get("expires_at")).toInstant().isAfter(Instant.now());
    }
    private void authorizedService(Identity.Actor actor) {
        if(!actor.transaction()) throw ApiError.denied();
    }
    private void lockOrder(Identity.Actor actor,String order) {
        commerce.order(actor,order);
        commerce.one("ORDER_NOT_FOUND","SELECT id FROM orders WHERE tenant=? AND id=? FOR UPDATE",actor.tenant(),order);
    }
    private Map<String,Object> getIntent(Identity.Actor actor,String intent) {
        var row=commerce.one("INVALID_INTENT","SELECT * FROM business_intents WHERE tenant=? AND id=?",actor.tenant(),intent);
        commerce.order(actor,s(row,"order_id"));
        return row;
    }
    Map<String,Object> find(Identity.Actor actor,String intent) {
        var result=getIntent(actor,intent);
        if("AUTHORIZED".equals(result.get("status"))) {
            var approval=commerce.one("APPROVAL_REQUIRED","SELECT * FROM approvals WHERE tenant=? AND id=?",
                actor.tenant(),result.get("approval_id"));
            if("REVOKED".equals(approval.get("status"))) result.put("status","REVOKED");
            else if(expired(result) || expired(approval)) result.put("status","EXPIRED");
        }
        return result;
    }
    Map<String,Object> cancel(Identity.Actor actor,String intent) {
        Identity.requireRole(actor,Identity.Role.CUSTOMER,Identity.Role.ADMIN);
        return tx.execute(status->{
            var row=getIntent(actor,intent);
            lockOrder(actor,s(row,"order_id"));
            if(db.update("""
                UPDATE business_intents SET status='CANCELLED',updated_at=now()
                WHERE tenant=? AND id=? AND status='AUTHORIZED'
                """,actor.tenant(),intent)!=1) throw ApiError.conflict("ILLEGAL_INTENT_TRANSITION");
            return getIntent(actor,intent);
        });
    }
    Map<String,Object> orderIntents(Identity.Actor actor,String order,String status) {
        commerce.order(actor,order);
        if(status!=null && !Set.of("AUTHORIZED","EXECUTING","COMPLETED","FAILED","UNRESOLVED","CANCELLED","EXPIRED","REVOKED").contains(status))
            throw ApiError.bad("INVALID_INTENT_STATUS");
        return Map.of("intents",db.queryForList("""
            SELECT q.* FROM (
                SELECT i.tenant,i.id,i.order_id,i.amount_minor,i.currency,i.created_at,
                    CASE WHEN i.status='AUTHORIZED' AND a.status='REVOKED' THEN 'REVOKED'
                         WHEN i.status='AUTHORIZED' AND LEAST(i.expires_at,a.expires_at)<=now() THEN 'EXPIRED'
                         ELSE i.status END AS status
                FROM business_intents i JOIN approvals a ON a.tenant=i.tenant AND a.id=i.approval_id
                WHERE i.tenant=? AND i.order_id=?
            ) q WHERE (CAST(? AS text) IS NULL OR q.status=?) ORDER BY q.created_at DESC LIMIT 100
            """,actor.tenant(),order,status,status));
    }
    Map<String,Object> effect(Identity.Actor actor,String effect) {
        var row=commerce.one("EFFECT_NOT_FOUND","SELECT * FROM transaction_effects WHERE tenant=? AND id=?",actor.tenant(),effect);
        commerce.order(actor,s(row,"order_id"));
        return view(row);
    }
    Map<String,Object> effects(Identity.Actor actor,String intent) {
        getIntent(actor,intent);
        return Map.of("effects",db.queryForList("SELECT * FROM transaction_effects WHERE tenant=? AND intent_id=?",
            actor.tenant(),intent).stream().map(RefundTransactions::view).toList());
    }

    Map<String,Object> create(Identity.Actor actor,String proposalId) {
        authorizedService(actor);
        return tx.execute(status->{
            var initial=commerce.proposal(actor,proposalId);
            lockOrder(actor,s(initial,"order_id"));
            var p=commerce.lockedProposal(actor,proposalId);
            if(!actor.id().equals(p.get("customer_id"))) throw ApiError.denied();
            var existing=db.queryForList("SELECT * FROM business_intents WHERE tenant=? AND proposal_id=?",actor.tenant(),proposalId);
            if(!existing.isEmpty()) return existing.getFirst();
            var approval=validate(actor,p);
            var payment=commerce.one("PAYMENT_REFERENCE_MISSING","SELECT * FROM commerce_payment_refs WHERE tenant=? AND order_id=?",
                actor.tenant(),p.get("order_id"));
            if(!Objects.equals(payment.get("currency"),p.get("currency"))) throw ApiError.conflict("APPROVAL_MISMATCH");
            String intent=id("intent");
            String fingerprint=hash(s(p,"fingerprint"),s(approval,"id"),s(payment,"payment_id"));
            db.update("""
                INSERT INTO business_intents(tenant,id,actor_id,customer_id,operation,order_id,item_id,
                    return_id,proposal_id,approval_id,payment_id,amount_minor,currency,quantity,
                    fingerprint,proposal_fingerprint,schema_version,status,expires_at)
                VALUES (?,?,?,?,'REFUND',?,?,?,?,?,?,?,?,?,?,?,1,'AUTHORIZED',?)
                """,actor.tenant(),intent,actor.id(),p.get("customer_id"),p.get("order_id"),p.get("item_id"),
                p.get("return_id"),proposalId,approval.get("id"),payment.get("payment_id"),p.get("amount_minor"),
                p.get("currency"),p.get("quantity"),fingerprint,p.get("fingerprint"),approval.get("expires_at"));
            LOG.info("transaction intent={} transition=AUTHORIZED",intent);
            return getIntent(actor,intent);
        });
    }

    private Map<String,Object> validate(Identity.Actor actor,Map<String,Object> p) {
        var approval=commerce.one("APPROVAL_REQUIRED","SELECT * FROM approvals WHERE tenant=? AND proposal_id=? FOR UPDATE",
            actor.tenant(),p.get("id"));
        if("REVOKED".equals(approval.get("status")) || "SUPERSEDED".equals(p.get("status")))
            throw ApiError.conflict("APPROVAL_REVOKED");
        if(expired(approval) || expired(p)) throw ApiError.conflict("APPROVAL_EXPIRED");
        if(!"APPROVED".equals(approval.get("status")) || !"APPROVED".equals(p.get("status"))
                || approval.get("consumed_at")!=null) throw ApiError.conflict("APPROVAL_REQUIRED");
        if(!Objects.equals(approval.get("approved_amount"),p.get("amount_minor"))
                || !Objects.equals(approval.get("approved_fingerprint"),p.get("fingerprint")))
            throw ApiError.conflict("APPROVAL_MISMATCH");
        var quote=commerce.quote(actor,new Api.QuoteForm(s(p,"order_id"),null,s(p,"item_id"),s(p,"return_id"),(int)n(p,"quantity")));
        if(!quote.eligible() || quote.refund_amount_minor()!=n(p,"amount_minor")
                || !commerce.fingerprint(actor.tenant(),s(p,"customer_id"),n(p,"version"),quote).equals(p.get("fingerprint")))
            throw ApiError.conflict("APPROVAL_MISMATCH");
        return approval;
    }

    Map<String,Object> execute(Identity.Actor actor,String intent,Audit audit) {
        authorizedService(actor);
        long start=System.nanoTime();
        Admission admission;
        try {
            admission=tx.execute(status->admit(actor,intent,audit));
        } catch(ApiError denied) {
            if(denied.code.startsWith("APPROVAL_")) {
                try {
                    db.update("INSERT INTO transaction_denials(tenant,intent_id,code) VALUES (?,?,?)",
                        actor.tenant(),intent,denied.code);
                } catch(DataAccessException unavailable) {
                    LOG.warn("transaction approval rejection counter unavailable");
                }
            }
            throw denied;
        } catch(DataAccessException | TransactionException failure) {
            LOG.warn("transaction intent={} admission=LEDGER_UNAVAILABLE",intent);
            throw new ApiError(503,"LEDGER_UNAVAILABLE");
        }
        if(admission==null) throw new ApiError(503,"LEDGER_UNAVAILABLE");
        if(admission.claim()==null) return admission.replay();
        Claim claim=admission.claim();
        var receipt=sandbox.refund(claim);
        try {
            Map<String,Object> result=tx.execute(status->settle(actor,claim,receipt,audit));
            LOG.info("transaction intent={} effect={} state={} duration_ms={}",intent,claim.effect(),
                Objects.requireNonNull(result).get("status"),(System.nanoTime()-start)/1_000_000);
            return result;
        } catch(RuntimeException failure) {
            LOG.warn("transaction intent={} effect={} settlement=LEDGER_UNAVAILABLE",intent,claim.effect());
            try {
                return tx.execute(status->settle(actor,claim,new SandboxRefundClient.Receipt(null,"LOCAL_SETTLEMENT_FAILED",false),audit));
            } catch(RuntimeException unavailable) {
                // The durable EXECUTING claim remains a fence even if the second transaction fails.
                return unknown(claim,"LOCAL_SETTLEMENT_FAILED");
            }
        }
    }

    private Admission admit(Identity.Actor actor,String intent,Audit audit) {
        var initial=getIntent(actor,intent);
        lockOrder(actor,s(initial,"order_id"));
        var row=getIntent(actor,intent);
        if(!actor.id().equals(row.get("actor_id"))) throw ApiError.denied();
        var existing=db.queryForList("SELECT * FROM transaction_effects WHERE tenant=? AND intent_id=?",actor.tenant(),intent);
        if(!existing.isEmpty()) {
            var current=existing.getFirst();
            record(actor.tenant(),s(current,"id"),"REPLAY_BLOCKED",s(current,"status"),audit);
            return new Admission(null,view(current));
        }
        if(!sandbox.configured()) throw new ApiError(503,"PAYMENT_SANDBOX_NOT_CONFIGURED");
        if(!"AUTHORIZED".equals(row.get("status"))) throw ApiError.conflict("ILLEGAL_INTENT_TRANSITION");
        if(expired(row)) throw ApiError.conflict("APPROVAL_EXPIRED");
        var proposal=commerce.lockedProposal(actor,s(row,"proposal_id"));
        var approval=validate(actor,proposal);
        var payment=commerce.one("PAYMENT_REFERENCE_MISSING","SELECT * FROM commerce_payment_refs WHERE tenant=? AND order_id=?",
            actor.tenant(),row.get("order_id"));
        if(!row.get("approval_id").equals(approval.get("id")) || !row.get("proposal_fingerprint").equals(proposal.get("fingerprint"))
                || !Objects.equals(row.get("amount_minor"),proposal.get("amount_minor"))
                || !Objects.equals(row.get("currency"),proposal.get("currency"))
                || !Objects.equals(row.get("currency"),payment.get("currency"))
                || !Objects.equals(row.get("payment_id"),payment.get("payment_id"))
                || !row.get("fingerprint").equals(hash(s(proposal,"fingerprint"),s(approval,"id"),s(payment,"payment_id"))))
            throw ApiError.conflict("APPROVAL_MISMATCH");
        if(!db.queryForList("""
            SELECT id FROM transaction_effects WHERE tenant=? AND order_id=?
            AND status IN ('PREPARED','EXECUTING','UNKNOWN')
            """,actor.tenant(),row.get("order_id")).isEmpty()) throw ApiError.conflict("EXTERNAL_OUTCOME_UNKNOWN");
        String effect=id("effect"), key=id("nexus"), merchant=effect;
        Claim claim=new Claim(actor.tenant(),intent,effect,s(row,"order_id"),s(row,"payment_id"),merchant,key,n(row,"amount_minor"),s(row,"currency"));
        db.update("""
            INSERT INTO transaction_effects(tenant,id,intent_id,order_id,provider,merchant_reference,idempotency_key,
                request_fingerprint,amount_minor,currency,status,certainty,attempt_count,version)
            VALUES (?,?,?,?,'payment-sandbox',?,?,?,?,?,'PREPARED','NOT_ATTEMPTED',0,1)
            """,claim.tenant(),effect,intent,claim.order(),merchant,key,
            hash(claim.payment(),Long.toString(claim.amount()),claim.currency(),merchant,key),claim.amount(),claim.currency());
        record(claim.tenant(),effect,"PREPARED",null,audit);
        if(db.update("""
            UPDATE transaction_effects SET status='EXECUTING',certainty='UNKNOWN',attempt_count=1,
                version=version+1,updated_at=now() WHERE tenant=? AND id=? AND status='PREPARED'
            """,claim.tenant(),effect)!=1) throw ApiError.conflict("INTENT_ALREADY_EXECUTING");
        intentState(claim,"AUTHORIZED","EXECUTING");
        record(claim.tenant(),effect,"EXECUTING",null,audit);
        return new Admission(claim,null);
    }

    private Map<String,Object> settle(Identity.Actor actor,Claim claim,SandboxRefundClient.Receipt receipt,Audit audit) {
        lockOrder(actor,claim.order());
        var row=getIntent(actor,claim.intent());
        String state=receipt.externalId()!=null?"COMMITTED":receipt.noEffect()?"FAILED":"UNKNOWN";
        String certainty=switch(state) {
            case "COMMITTED" -> "EFFECT_CONFIRMED"; case "FAILED" -> "NO_EFFECT_CONFIRMED"; default -> "UNKNOWN";
        };
        if(db.update("""
            UPDATE transaction_effects SET status=?,certainty=?,external_refund_id=?,error_code=?,
              version=version+1,updated_at=now() WHERE tenant=? AND id=? AND status='EXECUTING'
            """,state,certainty,receipt.externalId(),receipt.code(),claim.tenant(),claim.effect())!=1)
            throw ApiError.conflict("ILLEGAL_EFFECT_TRANSITION");
        if("COMMITTED".equals(state)) {
            if(db.update("""
                UPDATE order_items SET refunded_minor=refunded_minor+? WHERE tenant=? AND order_id=?
                AND id=? AND refundable_minor-refunded_minor>=?
                """,claim.amount(),claim.tenant(),claim.order(),row.get("item_id"),claim.amount())!=1)
                throw ApiError.bad("REFUND_LIMIT_EXCEEDED");
            if(db.update("""
                UPDATE orders SET version=version+1,payment_status=CASE WHEN
                 (SELECT SUM(i.refunded_minor) FROM order_items i WHERE i.tenant=orders.tenant AND i.order_id=orders.id)=total_minor
                 THEN 'REFUNDED' ELSE 'PARTIALLY_REFUNDED' END
                WHERE tenant=? AND id=? AND total_minor>=
                 (SELECT SUM(i.refunded_minor) FROM order_items i WHERE i.tenant=orders.tenant AND i.order_id=orders.id)
                """,claim.tenant(),claim.order())!=1) throw ApiError.bad("REFUND_LIMIT_EXCEEDED");
            db.update("INSERT INTO refund_history VALUES (?,?,?,?,?,?,now())",claim.tenant(),receipt.externalId(),
                claim.order(),row.get("item_id"),claim.amount(),claim.currency());
            if(db.update("UPDATE approvals SET consumed_at=now() WHERE tenant=? AND id=? AND consumed_at IS NULL",
                    claim.tenant(),row.get("approval_id"))!=1) throw ApiError.conflict("APPROVAL_MISMATCH");
        }
        intentState(claim,"EXECUTING",switch(state) {
            case "COMMITTED" -> "COMPLETED"; case "FAILED" -> "FAILED"; default -> "UNRESOLVED";
        });
        record(claim.tenant(),claim.effect(),state,receipt.code(),audit);
        return effect(actor,claim.effect());
    }
    private void intentState(Claim claim,String from,String to) {
        if(db.update("UPDATE business_intents SET status=?,updated_at=now() WHERE tenant=? AND id=? AND status=?",
                to,claim.tenant(),claim.intent(),from)!=1) throw ApiError.conflict("ILLEGAL_INTENT_TRANSITION");
    }
    private void record(String tenant,String effect,String state,String code,Audit audit) {
        db.update("""
            INSERT INTO effect_events(tenant,effect_id,state,code,run_ref,tool_call_ref,execution_ref,trace_ref)
            VALUES (?,?,?,?,?,?,?,?)
            """,tenant,effect,state,code,audit.run(),audit.call(),audit.execution(),audit.trace());
    }
    private static Map<String,Object> view(Map<String,Object> row) {
        String state=s(row,"status");
        Map<String,Object> result=new LinkedHashMap<>();
        result.put("effect_id",row.get("id"));
        result.put("intent_id",row.get("intent_id"));
        result.put("status",state);
        result.put("amount_minor",row.get("amount_minor"));
        result.put("currency",row.get("currency"));
        result.put("external_refund_id",row.get("external_refund_id"));
        result.put("external_effect_certainty",row.get("certainty"));
        result.put("requires_reconciliation",Set.of("UNKNOWN","EXECUTING").contains(state));
        result.put("retry_allowed",false);
        result.put("error_code",row.get("error_code"));
        result.put("attempt_count",row.get("attempt_count"));
        return result;
    }
    private static Map<String,Object> unknown(Claim claim,String code) {
        return Map.of("intent_id",claim.intent(),"effect_id",claim.effect(),"status","UNKNOWN",
            "external_effect_certainty","UNKNOWN","requires_reconciliation",true,"retry_allowed",false,"error_code",code);
    }
    private static String hash(String... values) {
        try {
            var digest=MessageDigest.getInstance("SHA-256");
            for(String value:values) {
                byte[] bytes=value.getBytes(StandardCharsets.UTF_8);
                digest.update(Integer.toString(bytes.length).getBytes(StandardCharsets.US_ASCII));
                digest.update((byte)':');
                digest.update(bytes);
            }
            return HexFormat.of().formatHex(digest.digest());
        } catch(NoSuchAlgorithmException impossible) { throw new IllegalStateException(impossible); }
    }

    Map<String,Object> metrics(Identity.Actor actor) {
        Identity.requireRole(actor,Identity.Role.ADMIN);
        String tenant=actor.tenant();
        var result=commerce.one("METRICS_UNAVAILABLE","""
            SELECT count(*) FILTER (WHERE attempt_count>0) AS admitted,
                count(*) FILTER (WHERE status='COMMITTED') AS committed,
                count(*) FILTER (WHERE status='UNKNOWN') AS unknown,
                count(*) FILTER (WHERE status='EXECUTING') AS in_progress,
                COALESCE(SUM(extract(epoch FROM updated_at-created_at)*1000)
                    FILTER (WHERE status IN ('COMMITTED','UNKNOWN','FAILED')),0) AS settled_duration_ms
            FROM transaction_effects WHERE tenant=?
            """,tenant);
        result.put("intents",db.queryForObject("SELECT count(*) FROM business_intents WHERE tenant=?",Long.class,tenant));
        result.put("approval_rejections",db.queryForObject("SELECT count(*) FROM transaction_denials WHERE tenant=?",Long.class,tenant));
        result.put("replay_blocks",db.queryForObject("SELECT count(*) FROM effect_events WHERE tenant=? AND state='REPLAY_BLOCKED'",Long.class,tenant));
        return result;
    }
}
