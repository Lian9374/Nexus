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

    record Audit(String run,String call,String execution,String trace) {
        static Audit empty() { return new Audit(null,null,null,null); }
    }

    record Claim(String tenant,String intent,String effect,String order,String item,String payment,
                 String merchant,String key,long amount,String currency,String attemptId,
                 String ownerId,long ownershipEpoch,String reservationId) {}

    private record PrepareResult(String effectId,String orderId,String reservationId,
                                 boolean needsLocalFinalization,Map<String,Object> replay) {}

    private record AcquireResult(Claim claim,Map<String,Object> replay) {}

    private record OutcomeResult(String state,String effectId,String orderId,Map<String,Object> view) {}

    private final JdbcTemplate db;
    private final Commerce commerce;
    private final SandboxRefundClient sandbox;
    private final ResourceReservationService reservations;
    private final ResourceCoordinator resourceCoordinator;
    private final ExecutionOwnershipService ownership;
    private final DistributedLeaseService leases;
    private final TransactionalOutboxService outbox;
    private final ProviderCapabilities providerCapabilities;
    private final TransactionFaultInjector faults;
    private final TransactionTemplate tx;

    RefundTransactions(
        JdbcTemplate db,
        Commerce commerce,
        SandboxRefundClient sandbox,
        ResourceReservationService reservations,
        ResourceCoordinator resourceCoordinator,
        ExecutionOwnershipService ownership,
        DistributedLeaseService leases,
        TransactionalOutboxService outbox,
        ProviderCapabilities providerCapabilities,
        TransactionFaultInjector faults,
        PlatformTransactionManager manager
    ) {
        this.db=db;
        this.commerce=commerce;
        this.sandbox=sandbox;
        this.reservations=reservations;
        this.resourceCoordinator=resourceCoordinator;
        this.ownership=ownership;
        this.leases=leases;
        this.outbox=outbox;
        this.providerCapabilities=providerCapabilities;
        this.faults=faults;
        this.tx=new TransactionTemplate(manager);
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
    void lockOrder(Identity.Actor actor,String order) {
        commerce.order(actor,order);
        resourceCoordinator.lockRefundHierarchy(actor.tenant(),order,null,null);
    }
    Map<String,Object> getIntent(Identity.Actor actor,String intent) {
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
            if(!db.queryForList("""
                SELECT id FROM transaction_effects WHERE tenant=? AND intent_id=?
                AND status IN ('EXECUTING','EXTERNAL_CONFIRMED','FINALIZING','FINALIZATION_PENDING','UNKNOWN','RECONCILIATION_REQUIRED','COMMITTED')
                """,actor.tenant(),intent).isEmpty()) {
                throw ApiError.conflict("ILLEGAL_INTENT_TRANSITION");
            }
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
            actor.tenant(),intent).stream().map(this::view).toList());
    }

    Map<String,Object> attempts(Identity.Actor actor,String effectId) {
        var row=commerce.one("EFFECT_NOT_FOUND","SELECT * FROM transaction_effects WHERE tenant=? AND id=?",actor.tenant(),effectId);
        commerce.order(actor,s(row,"order_id"));
        return Map.of("effect_id",effectId,"attempts",db.queryForList(
            "SELECT * FROM execution_attempts WHERE tenant=? AND effect_id=? ORDER BY attempt_number ASC",
            actor.tenant(),effectId));
    }

    Map<String,Object> orderBalance(Identity.Actor actor,String orderId) {
        commerce.order(actor,orderId);
        return reservations.orderBalance(actor.tenant(),orderId);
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
            CanonicalBusinessIdentity canonical=CanonicalBusinessIdentity.forRefundReturnLine(
                actor.tenant(),s(p,"order_id"),s(p,"item_id"),s(p,"return_id"),s(payment,"payment_id")
            );
            String identityFp=canonical.fingerprint();

            // Atomic business identity uniqueness check (P3.3.05 / P3.3.06)
            var activeReg=db.queryForList("""
                SELECT r.registry_id, r.intent_id, i.status AS intent_status, i.amount_minor,
                       i.approval_id, e.id AS effect_id, e.status AS effect_status
                FROM business_identity_registry r
                JOIN business_intents i ON i.tenant=r.tenant AND i.id=r.intent_id
                LEFT JOIN transaction_effects e ON e.tenant=i.tenant AND e.intent_id=i.id
                WHERE r.tenant=? AND r.identity_fingerprint=? AND r.status IN ('ACTIVE','TERMINAL')
                FOR UPDATE OF r
                """,actor.tenant(),identityFp);
            if(!activeReg.isEmpty()) {
                var reg=activeReg.getFirst();
                String effStatus=reg.get("effect_status")==null?null:s(reg,"effect_status");
                String intStatus=s(reg,"intent_status");
                if(effStatus!=null) {
                    if("COMMITTED".equals(effStatus)) {
                        throw ApiError.conflict("OBLIGATION_ALREADY_REFUNDED");
                    }
                    if(TransactionStateMachine.UNFINISHED_STATES.contains(effStatus)) {
                        throw ApiError.conflict("UNRESOLVED_REFUND_OBLIGATION");
                    }
                    // NO_EFFECT_CONFIRMED / FAILED terminal -> supersede to allow new authorized attempt
                    db.update("UPDATE business_identity_registry SET status='SUPERSEDED',updated_at=now() WHERE tenant=? AND registry_id=?",
                        actor.tenant(),reg.get("registry_id"));
                } else {
                    var oldApproval=db.queryForMap("SELECT status,expires_at FROM approvals WHERE tenant=? AND id=?",
                        actor.tenant(),reg.get("approval_id"));
                    boolean dead="CANCELLED".equals(intStatus)
                        || "REVOKED".equals(oldApproval.get("status"))
                        || expired(oldApproval);
                    if(dead) {
                        db.update("UPDATE business_identity_registry SET status='SUPERSEDED',updated_at=now() WHERE tenant=? AND registry_id=?",
                            actor.tenant(),reg.get("registry_id"));
                    } else if(Objects.equals(reg.get("amount_minor"),p.get("amount_minor"))) {
                        return getIntent(actor,s(reg,"intent_id"));
                    } else {
                        throw ApiError.conflict("INTENT_CONFLICT");
                    }
                }
            }

            db.update("""
                INSERT INTO business_intents(tenant,id,actor_id,customer_id,operation,order_id,item_id,
                    return_id,proposal_id,approval_id,payment_id,amount_minor,currency,quantity,
                    fingerprint,proposal_fingerprint,schema_version,status,expires_at,
                    canonical_identity,identity_fingerprint,business_obligation_id,identity_schema_version,mapping_version)
                VALUES (?,?,?,?,'REFUND',?,?,?,?,?,?,?,?,?,?,?,1,'AUTHORIZED',?,?,?,?,?,?)
                """,actor.tenant(),intent,actor.id(),p.get("customer_id"),p.get("order_id"),p.get("item_id"),
                p.get("return_id"),proposalId,approval.get("id"),payment.get("payment_id"),p.get("amount_minor"),
                p.get("currency"),p.get("quantity"),fingerprint,p.get("fingerprint"),approval.get("expires_at"),
                canonical.serialize(),identityFp,canonical.business_obligation_id(),
                CanonicalBusinessIdentity.SCHEMA_VERSION,ToolOperationMapping.MAPPING_VERSION);
            db.update("""
                INSERT INTO business_identity_registry(
                    tenant,registry_id,canonical_identity,identity_fingerprint,business_obligation_id,
                    intent_id,identity_schema_version,mapping_version,status
                ) VALUES (?,?,?,?,?,?,?,?,'ACTIVE')
                """,actor.tenant(),id("breg"),canonical.serialize(),identityFp,
                canonical.business_obligation_id(),intent,
                CanonicalBusinessIdentity.SCHEMA_VERSION,ToolOperationMapping.MAPPING_VERSION);
            LOG.info("transaction.intent.resolve intent={} obligation={} transition=AUTHORIZED",
                intent,canonical.business_obligation_id());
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

    /**
     * Re-validates approval & binding inside Transaction B for a PREPARED effect
     * whose resource reservation is already held in order_items.reserved_minor.
     */
    private Map<String,Object> validatePreparedApproval(Identity.Actor actor,Map<String,Object> p,Map<String,Object> intentRow,String effectId) {
        var approval=commerce.one("APPROVAL_REQUIRED","SELECT * FROM approvals WHERE tenant=? AND proposal_id=? FOR UPDATE",
            actor.tenant(),p.get("id"));
        if("REVOKED".equals(approval.get("status")) || "SUPERSEDED".equals(p.get("status")))
            throw ApiError.conflict("APPROVAL_REVOKED");
        if(expired(approval) || expired(p) || expired(intentRow)) throw ApiError.conflict("APPROVAL_EXPIRED");
        if(!"APPROVED".equals(approval.get("status")) || !"APPROVED".equals(p.get("status"))
                || approval.get("consumed_at")!=null) throw ApiError.conflict("APPROVAL_REQUIRED");
        if(!Objects.equals(approval.get("approved_amount"),p.get("amount_minor"))
                || !Objects.equals(approval.get("approved_fingerprint"),p.get("fingerprint")))
            throw ApiError.conflict("APPROVAL_MISMATCH");
        var reservation=reservations.findByEffect(actor.tenant(),effectId);
        if(reservation==null || !"RESERVED".equals(reservation.get("status"))
                || n(reservation,"amount_minor")!=n(intentRow,"amount_minor")) {
            throw ApiError.conflict("APPROVAL_MISMATCH");
        }
        return approval;
    }

    /**
     * Durable 4-transaction execution pipeline:
     * Transaction A (Prepare) -> Transaction B (Acquire Execution) ->
     * External Call -> Transaction C (Record Outcome) -> Transaction D (Local Finalization).
     */
    Map<String,Object> execute(Identity.Actor actor,String intent,Audit audit) {
        authorizedService(actor);
        long start=System.nanoTime();

        // --- Transaction A: Prepare ---
        PrepareResult prepared;
        try {
            prepared=tx.execute(status->prepare(actor,intent,audit));
        } catch(ApiError denied) {
            recordDenialIfApproval(actor.tenant(),intent,denied);
            throw denied;
        } catch(DataAccessException | TransactionException failure) {
            LOG.warn("transaction.execute intent={} stage=prepare error=LEDGER_UNAVAILABLE",intent);
            throw new ApiError(503,"LEDGER_UNAVAILABLE");
        }
        if(prepared==null) throw new ApiError(503,"LEDGER_UNAVAILABLE");
        if(prepared.replay()!=null) return prepared.replay();
        if(prepared.needsLocalFinalization()) {
            return finalizeLocalWithFallback(actor,prepared.effectId(),audit,true);
        }

        // Fault point F01: after PREPARED commit, before Acquire Execution
        faults.trigger("F01",prepared.orderId(),prepared.effectId());

        // --- Transaction B: Acquire Execution ---
        AcquireResult acquired;
        try {
            acquired=tx.execute(status->acquireExecution(actor,intent,prepared.effectId(),audit));
        } catch(ApiError denied) {
            recordDenialIfApproval(actor.tenant(),intent,denied);
            throw denied;
        } catch(DataAccessException | TransactionException failure) {
            LOG.warn("transaction.execute intent={} effect={} stage=acquire error=LEDGER_UNAVAILABLE",intent,prepared.effectId());
            throw new ApiError(503,"LEDGER_UNAVAILABLE");
        }
        if(acquired==null) throw new ApiError(503,"LEDGER_UNAVAILABLE");
        if(acquired.replay()!=null) return acquired.replay();
        Claim claim=acquired.claim();

        // Fault point F02: after EXECUTING commit, before external HTTP send
        faults.trigger("F02",claim.order(),claim.effect());

        // --- External Call (outside DB transaction) ---
        boolean injectF03=faults.shouldInjectSandboxAfterCommit(claim.order());
        LOG.info("transaction.provider.invoke intent={} effect={} attempt={} owner={} epoch={}",
            claim.intent(),claim.effect(),claim.attemptId(),claim.ownerId(),claim.ownershipEpoch());
        var receipt=sandbox.refund(claim,injectF03);

        // Fault point F04: after external response received, before Record Outcome commits
        faults.trigger("F04",claim.order(),claim.effect());

        // --- Transaction C: Record Outcome ---
        OutcomeResult recorded;
        try {
            recorded=tx.execute(status->recordOutcome(actor,claim,receipt,audit));
        } catch(ApiError error) {
            if("STALE_EXECUTION_OWNER".equals(error.code)) {
                recordOwnershipConflict(claim.tenant(),claim.effect(),claim.attemptId(),claim.ownerId(),claim.ownershipEpoch(),audit);
                throw error;
            }
            throw error;
        } catch(RuntimeException failure) {
            LOG.warn("transaction.outcome.persist intent={} effect={} error=LEDGER_UNAVAILABLE",claim.intent(),claim.effect());
            return unknownFallback(claim,"OUTCOME_PERSISTENCE_FAILED");
        }
        if(recorded==null) return unknownFallback(claim,"OUTCOME_PERSISTENCE_FAILED");

        if(!"EXTERNAL_CONFIRMED".equals(recorded.state())) {
            LOG.info("transaction.execute intent={} effect={} state={} duration_ms={}",
                intent,claim.effect(),recorded.state(),(System.nanoTime()-start)/1_000_000);
            return recorded.view();
        }

        // Fault point F05: after EXTERNAL_CONFIRMED commit, before Local Finalization
        faults.trigger("F05",claim.order(),claim.effect());

        // --- Transaction D: Local Finalization ---
        Map<String,Object> finalized=finalizeLocalWithFallback(actor,claim.effect(),audit,false);
        LOG.info("transaction.execute intent={} effect={} state={} duration_ms={}",
            intent,claim.effect(),finalized.get("status"),(System.nanoTime()-start)/1_000_000);
        return finalized;
    }

    private PrepareResult prepare(Identity.Actor actor,String intent,Audit audit) {
        var initial=getIntent(actor,intent);
        lockOrder(actor,s(initial,"order_id"));
        var row=getIntent(actor,intent);
        if(!actor.id().equals(row.get("actor_id"))) throw ApiError.denied();
        var existing=db.queryForList("SELECT * FROM transaction_effects WHERE tenant=? AND intent_id=?",actor.tenant(),intent);
        if(!existing.isEmpty()) {
            var current=existing.getFirst();
            String effectId=s(current,"id");
            String state=s(current,"status");
            String orderId=s(current,"order_id");
            if("PREPARED".equals(state)) {
                var res=reservations.findByEffect(actor.tenant(),effectId);
                String resId=res!=null?s(res,"reservation_id"):null;
                return new PrepareResult(effectId,orderId,resId,false,null);
            }
            if(TransactionStateMachine.LOCAL_FINALIZATION_ELIGIBLE_STATES.contains(state)) {
                return new PrepareResult(effectId,orderId,null,true,null);
            }
            recordEvent(actor.tenant(),effectId,"REPLAY_BLOCKED",state,audit,null,null,null,null,s(current,"certainty"),null);
            return new PrepareResult(effectId,orderId,null,false,view(current));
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
            AND status IN ('PREPARED','EXECUTING','EXTERNAL_CONFIRMED','FINALIZING','FINALIZATION_PENDING','UNKNOWN','RECONCILIATION_REQUIRED','MANUAL_REVIEW_REQUIRED')
            """,actor.tenant(),row.get("order_id")).isEmpty()) {
            throw ApiError.conflict("EXTERNAL_OUTCOME_UNKNOWN");
        }
        String effectId=id("effect");
        String idempotencyKey=id("nexus");
        String merchantReference=effectId;
        String orderId=s(row,"order_id");
        String itemId=s(row,"item_id");
        String resourceRef="order:"+orderId+"/item:"+itemId;
        long amount=n(row,"amount_minor");
        String currency=s(row,"currency");
        int quantity=(int)n(row,"quantity");
        String reqFingerprint=hash(s(row,"payment_id"),Long.toString(amount),currency,merchantReference,idempotencyKey);
        var capContract=providerCapabilities.resolveOrOpaque(
            ProviderCapabilities.PAYMENT_SANDBOX_ID,"REFUND",ProviderCapabilities.DEFAULT_ACCOUNT
        );

        db.update("""
            INSERT INTO transaction_effects(
                tenant,id,intent_id,order_id,operation_type,resource_reference,provider,
                merchant_reference,idempotency_key,request_fingerprint,amount_minor,currency,
                status,certainty,local_finalization_state,attempt_count,ownership_epoch,version,
                capability_version,provider_account_ref,policy_version
            ) VALUES (?,?,?,?,'REFUND',?,'payment-sandbox',?,?,?,?,?,'PREPARED','NOT_ATTEMPTED','NOT_STARTED',0,0,1,?,?,?)
            """,actor.tenant(),effectId,intent,orderId,resourceRef,merchantReference,idempotencyKey,
            reqFingerprint,amount,currency,capContract.capability_version(),capContract.provider_account_ref(),
            RecoveryPolicyEngine.POLICY_VERSION);
        String reservationId=reservations.reserve(actor.tenant(),effectId,intent,orderId,itemId,amount,currency,quantity);
        recordEvent(actor.tenant(),effectId,"PREPARED",null,audit,null,null,null,reservationId,"NOT_ATTEMPTED",null);
        LOG.info("transaction.effect.prepare intent={} effect={} reservation={}",intent,effectId,reservationId);
        return new PrepareResult(effectId,orderId,reservationId,false,null);
    }

    private AcquireResult acquireExecution(Identity.Actor actor,String intent,String effectId,Audit audit) {
        var row=getIntent(actor,intent);
        String orderId=s(row,"order_id");
        lockOrder(actor,orderId);
        var effectRow=commerce.one("EFFECT_NOT_FOUND","SELECT * FROM transaction_effects WHERE tenant=? AND id=? FOR UPDATE",
            actor.tenant(),effectId);
        String currentState=s(effectRow,"status");
        if(!"PREPARED".equals(currentState)) {
            recordEvent(actor.tenant(),effectId,"REPLAY_BLOCKED",currentState,audit,null,null,null,null,s(effectRow,"certainty"),null);
            return new AcquireResult(null,view(effectRow));
        }
        if(!"AUTHORIZED".equals(row.get("status"))) throw ApiError.conflict("ILLEGAL_INTENT_TRANSITION");
        var proposal=commerce.lockedProposal(actor,s(row,"proposal_id"));
        validatePreparedApproval(actor,proposal,row,effectId);

        // Fault point F07: ownership contention window
        faults.trigger("F07",orderId,effectId);

        TransactionStateMachine.requireTransition("PREPARED","EXECUTING");
        String ownerId=ownership.newOwnerId(audit.execution());
        long expectedVersion=n(effectRow,"version");
        ExecutionOwnershipService.Lease lease=ownership.acquire(
            actor.tenant(),effectId,ownerId,expectedVersion,ExecutionOwnershipService.DEFAULT_LEASE
        );
        leases.recordAcquisition(actor.tenant(),effectId,lease.ownerId(),"AGENT_RUN",lease.epoch(),DistributedLeaseService.DEFAULT_LEASE_SECONDS);

        String attemptId=id("attempt");
        db.update("""
            INSERT INTO execution_attempts(
                tenant,attempt_id,effect_id,attempt_number,execution_owner,ownership_epoch,
                request_fingerprint,idempotency_key,dispatch_state,outcome_certainty
            ) VALUES (?,?,?,?,?,?,?,?,'DISPATCH_POSSIBLE','UNKNOWN')
            """,actor.tenant(),attemptId,effectId,lease.attemptNumber(),lease.ownerId(),lease.epoch(),
            s(effectRow,"request_fingerprint"),s(effectRow,"idempotency_key"));
        intentState(actor.tenant(),intent,"AUTHORIZED","EXECUTING");
        var res=reservations.findByEffect(actor.tenant(),effectId);
        String reservationId=res!=null?s(res,"reservation_id"):null;
        recordEvent(actor.tenant(),effectId,"EXECUTING",null,audit,attemptId,lease.ownerId(),lease.epoch(),reservationId,"UNKNOWN",null);
        LOG.info("transaction.ownership.acquire intent={} effect={} attempt={} owner={} epoch={}",
            intent,effectId,attemptId,lease.ownerId(),lease.epoch());

        Claim claim=new Claim(
            actor.tenant(),intent,effectId,orderId,s(row,"item_id"),s(row,"payment_id"),
            s(effectRow,"merchant_reference"),s(effectRow,"idempotency_key"),
            n(effectRow,"amount_minor"),s(effectRow,"currency"),
            attemptId,lease.ownerId(),lease.epoch(),reservationId
        );
        return new AcquireResult(claim,null);
    }

    /**
     * Transaction C: persist external outcome with ownership & epoch verification.
     * Package-private so tests can directly verify F08 stale-owner protection.
     */
    OutcomeResult recordOutcome(Identity.Actor actor,Claim claim,SandboxRefundClient.Receipt receipt,Audit audit) {
        lockOrder(actor,claim.order());
        ownership.verifyActiveOwner(claim.tenant(),claim.effect(),claim.ownerId(),claim.ownershipEpoch());

        if(receipt.externalId()!=null) {
            TransactionStateMachine.requireTransition("EXECUTING","EXTERNAL_CONFIRMED");
            String evidenceRef="sandbox-refund:"+receipt.externalId();
            db.update("""
                UPDATE execution_attempts
                SET finished_at=now(), dispatch_state='CONFIRMED',
                    response_evidence_ref=?, outcome_certainty='EFFECT_CONFIRMED'
                WHERE tenant=? AND attempt_id=?
                """,evidenceRef,claim.tenant(),claim.attemptId());
            if(db.update("""
                UPDATE transaction_effects
                SET status='EXTERNAL_CONFIRMED', certainty='EFFECT_CONFIRMED',
                    external_refund_id=?, response_evidence_ref=?, local_finalization_state='PENDING',
                    error_code=NULL, version=version+1, updated_at=now()
                WHERE tenant=? AND id=? AND status='EXECUTING' AND execution_owner=? AND ownership_epoch=?
                """,receipt.externalId(),evidenceRef,claim.tenant(),claim.effect(),claim.ownerId(),claim.ownershipEpoch())!=1) {
                throw ApiError.conflict("STALE_EXECUTION_OWNER");
            }
            recordEvent(claim.tenant(),claim.effect(),"EXTERNAL_CONFIRMED",null,audit,
                claim.attemptId(),claim.ownerId(),claim.ownershipEpoch(),claim.reservationId(),"EFFECT_CONFIRMED",null);
            LOG.info("transaction.outcome.persist effect={} state=EXTERNAL_CONFIRMED external_ref={}",
                claim.effect(),receipt.externalId());
            return new OutcomeResult("EXTERNAL_CONFIRMED",claim.effect(),claim.order(),effect(actor,claim.effect()));
        }

        if(receipt.noEffect()) {
            TransactionStateMachine.requireTransition("EXECUTING","NO_EFFECT_CONFIRMED");
            db.update("""
                UPDATE execution_attempts
                SET finished_at=now(), dispatch_state='REJECTED',
                    error_category=?, outcome_certainty='NO_EFFECT_CONFIRMED'
                WHERE tenant=? AND attempt_id=?
                """,receipt.code(),claim.tenant(),claim.attemptId());
            if(db.update("""
                UPDATE transaction_effects
                SET status='NO_EFFECT_CONFIRMED', certainty='NO_EFFECT_CONFIRMED',
                    local_finalization_state='COMPLETED', error_code=?, version=version+1, updated_at=now()
                WHERE tenant=? AND id=? AND status='EXECUTING' AND execution_owner=? AND ownership_epoch=?
                """,receipt.code(),claim.tenant(),claim.effect(),claim.ownerId(),claim.ownershipEpoch())!=1) {
                throw ApiError.conflict("STALE_EXECUTION_OWNER");
            }
            reservations.release(claim.tenant(),claim.effect());
            intentState(claim.tenant(),claim.intent(),"EXECUTING","FAILED");
            recordEvent(claim.tenant(),claim.effect(),"NO_EFFECT_CONFIRMED",receipt.code(),audit,
                claim.attemptId(),claim.ownerId(),claim.ownershipEpoch(),claim.reservationId(),"NO_EFFECT_CONFIRMED",null);
            outbox.append(claim.tenant(),"EFFECT",claim.effect(),claim.ownershipEpoch(),"RESOURCE_RESERVATION_RELEASED",
                Map.of("effect_id",claim.effect(),"intent_id",claim.intent(),"order_id",claim.order(),"reason",Objects.toString(receipt.code(),"NO_EFFECT")));
            LOG.info("transaction.outcome.persist effect={} state=NO_EFFECT_CONFIRMED code={}",claim.effect(),receipt.code());
            return new OutcomeResult("NO_EFFECT_CONFIRMED",claim.effect(),claim.order(),effect(actor,claim.effect()));
        }

        TransactionStateMachine.requireTransition("EXECUTING","UNKNOWN");
        db.update("""
            UPDATE execution_attempts
            SET finished_at=now(), dispatch_state='OUTCOME_UNKNOWN',
                error_category=?, outcome_certainty='UNKNOWN'
            WHERE tenant=? AND attempt_id=?
            """,receipt.code(),claim.tenant(),claim.attemptId());
        if(db.update("""
            UPDATE transaction_effects
            SET status='UNKNOWN', certainty='UNKNOWN', error_code=?, version=version+1, updated_at=now()
            WHERE tenant=? AND id=? AND status='EXECUTING' AND execution_owner=? AND ownership_epoch=?
            """,receipt.code(),claim.tenant(),claim.effect(),claim.ownerId(),claim.ownershipEpoch())!=1) {
            throw ApiError.conflict("STALE_EXECUTION_OWNER");
        }
        reservations.holdForReconciliation(claim.tenant(),claim.effect());
        intentState(claim.tenant(),claim.intent(),"EXECUTING","UNRESOLVED");
        recordEvent(claim.tenant(),claim.effect(),"UNKNOWN",receipt.code(),audit,
            claim.attemptId(),claim.ownerId(),claim.ownershipEpoch(),claim.reservationId(),"UNKNOWN","RECONCILE_EXTERNAL");
        outbox.append(claim.tenant(),"EFFECT",claim.effect(),claim.ownershipEpoch(),"REFUND_OUTCOME_UNKNOWN",
            Map.of("effect_id",claim.effect(),"intent_id",claim.intent(),"order_id",claim.order(),"error_code",Objects.toString(receipt.code(),"UNKNOWN")));
        LOG.info("transaction.outcome.persist effect={} state=UNKNOWN code={}",claim.effect(),receipt.code());
        return new OutcomeResult("UNKNOWN",claim.effect(),claim.order(),effect(actor,claim.effect()));
    }

    /**
     * Transaction D: idempotent local finalization for an EXTERNAL_CONFIRMED / FINALIZATION_PENDING effect.
     * Never calls the external payment provider.
     */
    Map<String,Object> finalizeLocalWithFallback(Identity.Actor actor,String effectId,Audit audit,boolean recovery) {
        try {
            return tx.execute(status->finalizeLocal(actor,effectId,audit,recovery));
        } catch(RuntimeException failure) {
            LOG.warn("transaction.local.finalize effect={} recovery={} error={}",effectId,recovery,failure.getMessage());
            try {
                return tx.execute(status->markFinalizationPending(actor,effectId,"LOCAL_FINALIZATION_FAILED",audit));
            } catch(RuntimeException unavailable) {
                return effect(actor,effectId);
            }
        }
    }

    private Map<String,Object> finalizeLocal(Identity.Actor actor,String effectId,Audit audit,boolean recovery) {
        var initial=commerce.one("EFFECT_NOT_FOUND","SELECT * FROM transaction_effects WHERE tenant=? AND id=?",actor.tenant(),effectId);
        String orderId=s(initial,"order_id");
        lockOrder(actor,orderId);
        var effectRow=commerce.one("EFFECT_NOT_FOUND","SELECT * FROM transaction_effects WHERE tenant=? AND id=? FOR UPDATE",
            actor.tenant(),effectId);
        String state=s(effectRow,"status");
        if("COMMITTED".equals(state) && "COMPLETED".equals(effectRow.get("local_finalization_state"))) {
            return view(effectRow);
        }
        if(!TransactionStateMachine.LOCAL_FINALIZATION_ELIGIBLE_STATES.contains(state)
                || !"EFFECT_CONFIRMED".equals(effectRow.get("certainty"))
                || effectRow.get("external_refund_id")==null) {
            throw ApiError.conflict("ILLEGAL_EFFECT_TRANSITION");
        }
        String intentId=s(effectRow,"intent_id");
        var intentRow=getIntent(actor,intentId);
        String externalId=s(effectRow,"external_refund_id");
        long amount=n(effectRow,"amount_minor");
        String currency=s(effectRow,"currency");

        if(!"FINALIZING".equals(state)) {
            TransactionStateMachine.requireTransition(state,"FINALIZING");
            db.update("""
                UPDATE transaction_effects
                SET status='FINALIZING', local_finalization_state='IN_PROGRESS',
                    version=version+1, updated_at=now()
                WHERE tenant=? AND id=? AND status=?
                """,actor.tenant(),effectId,state);
        }

        // Fault point F06: during Local Finalization execution
        faults.trigger("F06",orderId,effectId);

        // Idempotent local business updates: never double-count refunded_minor or duplicate refund_history.
        boolean consumed=reservations.consume(actor.tenant(),effectId);
        if(consumed) {
            if(db.update("""
                UPDATE orders SET version=version+1, payment_status=CASE WHEN
                    (SELECT SUM(i.refunded_minor) FROM order_items i WHERE i.tenant=orders.tenant AND i.order_id=orders.id)=total_minor
                    THEN 'REFUNDED' ELSE 'PARTIALLY_REFUNDED' END
                WHERE tenant=? AND id=? AND total_minor>=
                    (SELECT SUM(i.refunded_minor) FROM order_items i WHERE i.tenant=orders.tenant AND i.order_id=orders.id)
                """,actor.tenant(),orderId)!=1) {
                throw ApiError.bad("REFUND_LIMIT_EXCEEDED");
            }
        }
        if(db.queryForList("SELECT id FROM refund_history WHERE tenant=? AND id=?",actor.tenant(),externalId).isEmpty()) {
            db.update("INSERT INTO refund_history VALUES (?,?,?,?,?,?,now())",
                actor.tenant(),externalId,orderId,intentRow.get("item_id"),amount,currency);
        }
        db.update("UPDATE approvals SET consumed_at=COALESCE(consumed_at,now()) WHERE tenant=? AND id=?",
            actor.tenant(),intentRow.get("approval_id"));
        db.update("""
            UPDATE business_intents SET status='COMPLETED', updated_at=now()
            WHERE tenant=? AND id=? AND status IN ('EXECUTING','UNRESOLVED','COMPLETED')
            """,actor.tenant(),intentId);

        TransactionStateMachine.requireTransition("FINALIZING","COMMITTED");
        db.update("""
            UPDATE transaction_effects
            SET status='COMMITTED', local_finalization_state='COMPLETED', error_code=NULL,
                version=version+1, updated_at=now()
            WHERE tenant=? AND id=? AND status='FINALIZING'
            """,actor.tenant(),effectId);
        db.update("""
            UPDATE business_identity_registry
            SET status='TERMINAL', updated_at=now()
            WHERE tenant=? AND intent_id=? AND status='ACTIVE'
            """,actor.tenant(),intentId);

        var res=reservations.findByEffect(actor.tenant(),effectId);
        String reservationId=res!=null?s(res,"reservation_id"):null;
        String decision=recovery?"LOCAL_FINALIZATION_RECOVERED":null;
        recordEvent(actor.tenant(),effectId,"COMMITTED",null,audit,
            null,Objects.toString(effectRow.get("execution_owner"),null),
            effectRow.get("ownership_epoch")==null?null:n(effectRow,"ownership_epoch"),
            reservationId,"EFFECT_CONFIRMED",decision);
        if(recovery) {
            recordEvent(actor.tenant(),effectId,"LOCAL_FINALIZATION_RECOVERED",null,audit,
                null,null,null,reservationId,"EFFECT_CONFIRMED","FINALIZE_LOCAL");
        }
        long aggVersion=n(effectRow,"version")+2;
        outbox.append(actor.tenant(),"EFFECT",effectId,aggVersion,"REFUND_COMMITTED",
            Map.of("effect_id",effectId,"intent_id",intentId,"order_id",orderId,
                "external_refund_id",externalId,"amount_minor",amount,"currency",currency));
        LOG.info("transaction.local.finalize effect={} state=COMMITTED recovery={}",effectId,recovery);
        return effect(actor,effectId);
    }

    private Map<String,Object> markFinalizationPending(Identity.Actor actor,String effectId,String code,Audit audit) {
        var effectRow=commerce.one("EFFECT_NOT_FOUND","SELECT * FROM transaction_effects WHERE tenant=? AND id=? FOR UPDATE",
            actor.tenant(),effectId);
        String state=s(effectRow,"status");
        if("COMMITTED".equals(state)) return view(effectRow);
        if(TransactionStateMachine.LOCAL_FINALIZATION_ELIGIBLE_STATES.contains(state)) {
            db.update("""
                UPDATE transaction_effects
                SET status='FINALIZATION_PENDING', local_finalization_state='PENDING',
                    error_code=?, version=version+1, updated_at=now()
                WHERE tenant=? AND id=?
                """,code,actor.tenant(),effectId);
            recordEvent(actor.tenant(),effectId,"FINALIZATION_PENDING",code,audit,
                null,null,null,null,"EFFECT_CONFIRMED","FINALIZE_LOCAL");
        }
        return effect(actor,effectId);
    }

    /**
     * Conservatively transition an indeterminate EXECUTING effect (e.g. after process crash)
     * to UNKNOWN / RECONCILIATION_REQUIRED without re-invoking the payment provider.
     */
    Map<String,Object> markExecutingUnknown(Identity.Actor actor,String effectId,String reasonCode,Audit audit) {
        return tx.execute(status->{
            var initial=commerce.one("EFFECT_NOT_FOUND","SELECT * FROM transaction_effects WHERE tenant=? AND id=?",actor.tenant(),effectId);
            lockOrder(actor,s(initial,"order_id"));
            var effectRow=commerce.one("EFFECT_NOT_FOUND","SELECT * FROM transaction_effects WHERE tenant=? AND id=? FOR UPDATE",
                actor.tenant(),effectId);
            String state=s(effectRow,"status");
            if(!"EXECUTING".equals(state)) {
                return view(effectRow);
            }
            TransactionStateMachine.requireTransition("EXECUTING","UNKNOWN");
            db.update("""
                UPDATE execution_attempts
                SET finished_at=COALESCE(finished_at,now()),
                    dispatch_state='OUTCOME_UNKNOWN',
                    error_category=?,
                    outcome_certainty='UNKNOWN'
                WHERE tenant=? AND effect_id=? AND finished_at IS NULL
                """,reasonCode,actor.tenant(),effectId);
            db.update("""
                UPDATE transaction_effects
                SET status='UNKNOWN', certainty='UNKNOWN', error_code=?,
                    version=version+1, updated_at=now()
                WHERE tenant=? AND id=? AND status='EXECUTING'
                """,reasonCode,actor.tenant(),effectId);
            reservations.holdForReconciliation(actor.tenant(),effectId);
            db.update("""
                UPDATE business_intents SET status='UNRESOLVED', updated_at=now()
                WHERE tenant=? AND id=? AND status='EXECUTING'
                """,actor.tenant(),s(effectRow,"intent_id"));
            recordEvent(actor.tenant(),effectId,"UNKNOWN",reasonCode,audit,
                null,Objects.toString(effectRow.get("execution_owner"),null),
                effectRow.get("ownership_epoch")==null?null:n(effectRow,"ownership_epoch"),
                null,"UNKNOWN","MARK_UNKNOWN_FOR_RECONCILIATION");
            return effect(actor,effectId);
        });
    }

    private void intentState(String tenant,String intent,String from,String to) {
        if(db.update("UPDATE business_intents SET status=?,updated_at=now() WHERE tenant=? AND id=? AND status=?",
                to,tenant,intent,from)!=1) throw ApiError.conflict("ILLEGAL_INTENT_TRANSITION");
    }

    private void recordDenialIfApproval(String tenant,String intent,ApiError denied) {
        if(denied.code.startsWith("APPROVAL_")) {
            try {
                db.update("INSERT INTO transaction_denials(tenant,intent_id,code) VALUES (?,?,?)",
                    tenant,intent,denied.code);
            } catch(DataAccessException unavailable) {
                LOG.warn("transaction approval rejection counter unavailable");
            }
        }
    }

    private void recordOwnershipConflict(String tenant,String effectId,String attemptId,String ownerId,long epoch,Audit audit) {
        try {
            tx.executeWithoutResult(status->recordEvent(
                tenant,effectId,"OWNERSHIP_CONFLICT","STALE_EXECUTION_OWNER",audit,
                attemptId,ownerId,epoch,null,"UNKNOWN",null
            ));
        } catch(RuntimeException ignored) {
            LOG.warn("transaction.ownership.conflict effect={} owner={} epoch={}",effectId,ownerId,epoch);
        }
    }

    void recordEvent(
        String tenant,String effect,String state,String code,Audit audit,
        String attemptId,String ownerId,Long ownershipEpoch,String reservationId,
        String certainty,String recoveryDecision
    ) {
        Audit a=audit==null?Audit.empty():audit;
        db.update("""
            INSERT INTO effect_events(
                tenant,effect_id,state,code,run_ref,tool_call_ref,execution_ref,trace_ref,
                attempt_id,owner_id,ownership_epoch,reservation_id,certainty,recovery_decision
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,tenant,effect,state,code,a.run(),a.call(),a.execution(),a.trace(),
            attemptId,ownerId,ownershipEpoch,reservationId,certainty,recoveryDecision);
    }

    Map<String,Object> view(Map<String,Object> row) {
        String state=s(row,"status");
        String providerId=Objects.toString(row.get("provider"),ProviderCapabilities.PAYMENT_SANDBOX_ID);
        Map<String,Object> result=new LinkedHashMap<>();
        result.put("effect_id",row.get("id"));
        result.put("intent_id",row.get("intent_id"));
        result.put("operation_type",row.get("operation_type"));
        result.put("resource_reference",row.get("resource_reference"));
        result.put("provider_id",providerId);
        result.put("status",state);
        result.put("amount_minor",row.get("amount_minor"));
        result.put("currency",row.get("currency"));
        result.put("external_refund_id",row.get("external_refund_id"));
        result.put("external_effect_certainty",row.get("certainty"));
        result.put("local_finalization_state",row.get("local_finalization_state"));
        result.put("requires_reconciliation",TransactionStateMachine.requiresReconciliation(state));
        result.put("retry_allowed",false);
        result.put("required_action",TransactionStateMachine.requiredAction(state));
        result.put("error_code",row.get("error_code"));
        result.put("attempt_count",row.get("attempt_count"));
        result.put("ownership_epoch",row.get("ownership_epoch"));
        result.put("version",row.get("version"));
        result.put("capability_version",row.get("capability_version"));
        result.put("reconciliation_attempts",row.get("reconciliation_attempts"));
        result.put("manual_review_id",row.get("manual_review_id"));
        if(TransactionStateMachine.requiresReconciliation(state)) {
            result.put("provider_capabilities",providerCapabilities.asMap(providerId));
        }
        return result;
    }

    /**
     * Check whether authorization is still valid for initiating a potentially effect-creating
     * safe retry (P3.2.08 boundary C: write retry requires valid non-revoked, non-expired approval).
     */
    String checkWriteAuthorizationError(String tenant,Map<String,Object> intentRow) {
        if(expired(intentRow)) return "APPROVAL_EXPIRED";
        var approvals=db.queryForList("SELECT * FROM approvals WHERE tenant=? AND id=?",tenant,intentRow.get("approval_id"));
        if(approvals.isEmpty()) return "APPROVAL_REQUIRED";
        var approval=approvals.getFirst();
        if("REVOKED".equals(approval.get("status"))) return "APPROVAL_REVOKED";
        if(expired(approval)) return "APPROVAL_EXPIRED";
        if(!"APPROVED".equals(approval.get("status")) || approval.get("consumed_at")!=null) return "APPROVAL_REQUIRED";
        var proposals=db.queryForList("SELECT * FROM proposals WHERE tenant=? AND id=?",tenant,intentRow.get("proposal_id"));
        if(proposals.isEmpty()) return "PROPOSAL_NOT_FOUND";
        var proposal=proposals.getFirst();
        if("SUPERSEDED".equals(proposal.get("status")) || "REVOKED".equals(proposal.get("status"))) return "APPROVAL_REVOKED";
        if(expired(proposal)) return "APPROVAL_EXPIRED";
        if(!Objects.equals(approval.get("approved_amount"),intentRow.get("amount_minor"))
                || !Objects.equals(approval.get("approved_fingerprint"),intentRow.get("proposal_fingerprint"))) {
            return "APPROVAL_MISMATCH";
        }
        return null;
    }

    /**
     * P3.2.08 Safe Retry Engine: reuses the exact same Effect, Intent, Merchant Reference,
     * stable Idempotency Key, and Request Fingerprint through unified execution ownership.
     * Never creates a new Idempotency Key or bypasses the Transaction Engine.
     */
    Map<String,Object> safeRetry(Identity.Actor actor,String effectId,Audit audit) {
        Claim claim=tx.execute(status->{
            var initial=commerce.one("EFFECT_NOT_FOUND","SELECT * FROM transaction_effects WHERE tenant=? AND id=?",
                actor.tenant(),effectId);
            String orderId=s(initial,"order_id");
            lockOrder(actor,orderId);
            var effectRow=commerce.one("EFFECT_NOT_FOUND","SELECT * FROM transaction_effects WHERE tenant=? AND id=? FOR UPDATE",
                actor.tenant(),effectId);
            String state=s(effectRow,"status");
            if(!Set.of("UNKNOWN","RECONCILIATION_REQUIRED").contains(state)) {
                return null;
            }
            String intentId=s(effectRow,"intent_id");
            var intentRow=getIntent(actor,intentId);
            String authError=checkWriteAuthorizationError(actor.tenant(),intentRow);
            if(authError!=null) {
                throw ApiError.conflict(authError);
            }
            var res=reservations.findByEffect(actor.tenant(),effectId);
            if(res==null || !Set.of("RESERVED","HELD_FOR_RECONCILIATION").contains(s(res,"status"))) {
                throw ApiError.conflict("RESERVATION_NOT_HELD");
            }
            TransactionStateMachine.requireTransition(state,"EXECUTING");
            String ownerId=ownership.newOwnerId(audit!=null?audit.execution():"safe-retry");
            ExecutionOwnershipService.Lease lease=ownership.acquireForSafeRetry(
                actor.tenant(),effectId,ownerId,n(effectRow,"version"),ExecutionOwnershipService.DEFAULT_LEASE
            );
            leases.recordAcquisition(actor.tenant(),effectId,lease.ownerId(),"RECOVERY_WORKER",lease.epoch(),DistributedLeaseService.DEFAULT_LEASE_SECONDS);
            String attemptId=id("attempt");
            db.update("""
                INSERT INTO execution_attempts(
                    tenant,attempt_id,effect_id,attempt_number,execution_owner,ownership_epoch,
                    request_fingerprint,idempotency_key,dispatch_state,outcome_certainty
                ) VALUES (?,?,?,?,?,?,?,?,'DISPATCH_POSSIBLE','UNKNOWN')
                """,actor.tenant(),attemptId,effectId,lease.attemptNumber(),lease.ownerId(),lease.epoch(),
                s(effectRow,"request_fingerprint"),s(effectRow,"idempotency_key"));
            db.update("UPDATE transaction_effects SET provider_calls=provider_calls+1 WHERE tenant=? AND id=?",
                actor.tenant(),effectId);
            db.update("UPDATE business_intents SET status='EXECUTING',updated_at=now() WHERE tenant=? AND id=? AND status IN ('UNRESOLVED','EXECUTING')",
                actor.tenant(),intentId);
            recordEvent(actor.tenant(),effectId,"SAFE_RETRY_EXECUTING",null,audit,
                attemptId,lease.ownerId(),lease.epoch(),s(res,"reservation_id"),"UNKNOWN","RETRY_WITH_EXISTING_KEY");
            return new Claim(
                actor.tenant(),intentId,effectId,orderId,s(intentRow,"item_id"),s(intentRow,"payment_id"),
                s(effectRow,"merchant_reference"),s(effectRow,"idempotency_key"),
                n(effectRow,"amount_minor"),s(effectRow,"currency"),
                attemptId,lease.ownerId(),lease.epoch(),s(res,"reservation_id")
            );
        });
        if(claim==null) {
            return effect(actor,effectId);
        }
        var receipt=sandbox.refund(claim,false);
        OutcomeResult recorded=tx.execute(status->recordOutcome(actor,claim,receipt,audit));
        if(recorded!=null && "EXTERNAL_CONFIRMED".equals(recorded.state())) {
            return finalizeLocalWithFallback(actor,effectId,audit,true);
        }
        return recorded!=null?recorded.view():unknownFallback(claim,"SAFE_RETRY_OUTCOME_UNKNOWN");
    }

    /**
     * Transition an UNKNOWN / EXECUTING / RECONCILIATION_REQUIRED effect to EXTERNAL_CONFIRMED
     * using verified reconciliation evidence, then run idempotent Local Finalization.
     */
    Map<String,Object> confirmFromEvidenceAndFinalize(
        Identity.Actor actor,
        String effectId,
        String externalRefundId,
        String evidenceRef,
        Audit audit
    ) {
        tx.executeWithoutResult(status->{
            var initial=commerce.one("EFFECT_NOT_FOUND","SELECT * FROM transaction_effects WHERE tenant=? AND id=?",
                actor.tenant(),effectId);
            lockOrder(actor,s(initial,"order_id"));
            var effectRow=commerce.one("EFFECT_NOT_FOUND","SELECT * FROM transaction_effects WHERE tenant=? AND id=? FOR UPDATE",
                actor.tenant(),effectId);
            String state=s(effectRow,"status");
            if("COMMITTED".equals(state) || TransactionStateMachine.LOCAL_FINALIZATION_ELIGIBLE_STATES.contains(state)) {
                return;
            }
            TransactionStateMachine.requireTransition(state,"EXTERNAL_CONFIRMED");
            db.update("""
                UPDATE transaction_effects
                SET status='EXTERNAL_CONFIRMED', certainty='EFFECT_CONFIRMED',
                    external_refund_id=?, response_evidence_ref=?, local_finalization_state='PENDING',
                    error_code=NULL, version=version+1, updated_at=now()
                WHERE tenant=? AND id=?
                """,externalRefundId,evidenceRef,actor.tenant(),effectId);
            recordEvent(actor.tenant(),effectId,"EXTERNAL_CONFIRMED",null,audit,
                null,null,null,null,"EFFECT_CONFIRMED","FINALIZE_LOCAL_STATE");
        });
        return finalizeLocalWithFallback(actor,effectId,audit,true);
    }

    private Map<String,Object> unknownFallback(Claim claim,String code) {
        Map<String,Object> result=new LinkedHashMap<>();
        result.put("intent_id",claim.intent());
        result.put("effect_id",claim.effect());
        result.put("status","UNKNOWN");
        result.put("external_effect_certainty","UNKNOWN");
        result.put("local_finalization_state","NOT_STARTED");
        result.put("requires_reconciliation",true);
        result.put("retry_allowed",false);
        result.put("required_action","RECONCILE_EXTERNAL");
        result.put("error_code",code);
        result.put("provider_capabilities",providerCapabilities.asMap(ProviderCapabilities.PAYMENT_SANDBOX_ID));
        return result;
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
                count(*) FILTER (WHERE status IN ('UNKNOWN','RECONCILIATION_REQUIRED')) AS unknown,
                count(*) FILTER (WHERE status='EXECUTING') AS in_progress,
                count(*) FILTER (WHERE status IN ('PREPARED','EXECUTING','EXTERNAL_CONFIRMED','FINALIZING','FINALIZATION_PENDING','UNKNOWN','RECONCILIATION_REQUIRED')) AS unfinished_effects,
                count(*) FILTER (WHERE status IN ('EXTERNAL_CONFIRMED','FINALIZING','FINALIZATION_PENDING')) AS pending_finalization,
                COALESCE(SUM(extract(epoch FROM updated_at-created_at)*1000)
                    FILTER (WHERE status IN ('COMMITTED','UNKNOWN','FAILED','NO_EFFECT_CONFIRMED')),0) AS settled_duration_ms
            FROM transaction_effects WHERE tenant=?
            """,tenant);
        result.put("intents",db.queryForObject("SELECT count(*) FROM business_intents WHERE tenant=?",Long.class,tenant));
        result.put("approval_rejections",db.queryForObject("SELECT count(*) FROM transaction_denials WHERE tenant=?",Long.class,tenant));
        result.put("replay_blocks",db.queryForObject("SELECT count(*) FROM effect_events WHERE tenant=? AND state='REPLAY_BLOCKED'",Long.class,tenant));
        result.put("ownership_conflicts",db.queryForObject("SELECT count(*) FROM effect_events WHERE tenant=? AND state='OWNERSHIP_CONFLICT'",Long.class,tenant));
        result.put("local_finalization_failures",db.queryForObject("SELECT count(*) FROM effect_events WHERE tenant=? AND state='FINALIZATION_PENDING'",Long.class,tenant));
        result.put("local_finalization_recoveries",db.queryForObject("SELECT count(*) FROM effect_events WHERE tenant=? AND state='LOCAL_FINALIZATION_RECOVERED'",Long.class,tenant));
        result.put("active_reservations",db.queryForObject("SELECT count(*) FROM resource_reservations WHERE tenant=? AND status IN ('RESERVED','HELD_FOR_RECONCILIATION')",Long.class,tenant));
        result.put("reconciliation_attempts",db.queryForObject("SELECT COALESCE(SUM(reconciliation_attempts),0)::bigint FROM transaction_effects WHERE tenant=?",Long.class,tenant));
        result.put("safe_retries",db.queryForObject("SELECT count(*) FROM effect_events WHERE tenant=? AND state='SAFE_RETRY_EXECUTING'",Long.class,tenant));
        result.put("manual_reviews",db.queryForObject("SELECT count(*) FROM manual_review_cases WHERE tenant=?",Long.class,tenant));
        result.put("evidence_conflicts",db.queryForObject("SELECT count(*) FROM reconciliation_evidence WHERE tenant=? AND verification_status='CONFLICT'",Long.class,tenant));
        result.put("budget_exhausted",db.queryForObject("SELECT count(*) FROM manual_review_cases WHERE tenant=? AND reason_code='RECOVERY_BUDGET_EXHAUSTED'",Long.class,tenant));
        result.put("intent_resolution_total",db.queryForObject("SELECT count(*) FROM intent_resolution_events WHERE tenant=?",Long.class,tenant));
        result.put("existing_intent_reused_total",db.queryForObject("SELECT count(*) FROM intent_resolution_events WHERE tenant=? AND resolution_type IN ('EXISTING_INTENT','UNRESOLVED_EXISTING_EFFECT')",Long.class,tenant));
        result.put("cross_tool_duplicate_blocked_total",db.queryForObject("SELECT count(*) FROM intent_resolution_events WHERE tenant=? AND cross_tool=true",Long.class,tenant));
        result.put("cross_session_duplicate_blocked_total",db.queryForObject("SELECT count(*) FROM intent_resolution_events WHERE tenant=? AND cross_session=true",Long.class,tenant));
        result.put("intent_conflict_total",db.queryForObject("SELECT count(*) FROM intent_resolution_events WHERE tenant=? AND resolution_type='INTENT_CONFLICT'",Long.class,tenant));
        result.put("ambiguous_resource_total",db.queryForObject("SELECT count(*) FROM intent_resolution_events WHERE tenant=? AND resolution_type='AMBIGUOUS_RESOURCE'",Long.class,tenant));
        result.put("authorized_new_intent_total",db.queryForObject("SELECT count(*) FROM intent_resolution_events WHERE tenant=? AND resolution_type='NEW_AUTHORIZED_INTENT'",Long.class,tenant));
        result.put("reconciliation_requested_total",db.queryForObject("SELECT count(*) FROM effect_events WHERE tenant=? AND recovery_decision='RECONCILE_FROM_REPLAN'",Long.class,tenant));
        result.put("resource_conflict_total",db.queryForObject("SELECT count(*) FROM coordination_events WHERE tenant=? AND event_kind IN ('RESOURCE_CONFLICT','RESERVATION_REJECTED')",Long.class,tenant));
        result.put("lease_expiration_total",db.queryForObject("SELECT count(*) FROM coordination_events WHERE tenant=? AND event_kind='LEASE_EXPIRED'",Long.class,tenant));
        result.put("stale_owner_rejected_total",db.queryForObject("SELECT count(*) FROM coordination_events WHERE tenant=? AND event_kind='STALE_OWNER_REJECTED'",Long.class,tenant));
        result.put("outbox_pending_total",db.queryForObject("SELECT count(*) FROM outbox_events WHERE tenant=? AND status IN ('PENDING','CLAIMED')",Long.class,tenant));
        result.put("outbox_publish_attempt_total",db.queryForObject("SELECT COALESCE(SUM(attempt_count),0)::bigint FROM outbox_events WHERE tenant=?",Long.class,tenant));
        result.put("inbox_duplicate_event_total",db.queryForObject("SELECT count(*) FROM coordination_events WHERE tenant=? AND event_kind='INBOX_DUPLICATE_EVENT'",Long.class,tenant));
        return result;
    }
}
