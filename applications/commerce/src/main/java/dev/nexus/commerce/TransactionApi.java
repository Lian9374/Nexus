package dev.nexus.commerce;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Positive;
import jakarta.validation.constraints.Size;
import java.util.Map;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/v1")
@ConditionalOnProperty(name="nexus.mode",havingValue="commerce",matchIfMissing=true)
class TransactionApi {
    record ProposalRef(@NotBlank @Size(max=80) String proposal_id) {}
    record IntentRef(@NotBlank @Size(max=80) String intent_id) {}
    record EffectRef(@NotBlank @Size(max=80) String effect_id) {}
    record FaultForm(@NotBlank @Size(max=80) String order_id, @NotBlank @Size(max=16) String point,
                     @Size(max=16) String mode, Boolean one_shot) {}
    record CapabilityModeForm(@NotBlank @Size(max=16) String level, @Size(max=32) String version,
                              Long idempotency_ttl_seconds, Long visibility_delay_ms) {}
    record StopSwitchForm(boolean stopped) {}
    record ManualResolveForm(@NotBlank @Size(max=32) String outcome, @Size(max=80) String external_refund_id,
                             @Size(max=240) String note) {}
    record WebhookForm(@NotBlank @Size(max=80) String event_id, @NotBlank @Size(max=80) String payment_id,
                       @NotBlank @Size(max=120) String merchant_reference, @NotBlank @Size(max=80) String external_refund_id,
                       @Positive long amount_minor, @NotBlank @Size(max=8) String currency,
                       @NotBlank @Size(max=32) String status) {}
    record ResolveForm(@Size(max=64) String tool_name, @Size(max=80) String intent_id,
                       @Size(max=80) String proposal_id, @Size(max=80) String order_id,
                       @Size(max=80) String item_id, @Size(max=80) String sku,
                       @Size(max=80) String return_line_id, Long amount_minor,
                       @Size(max=32) String amount, @Size(max=8) String currency) {}
    record RefundOrderItemForm(@NotBlank @Size(max=80) String order_id, @Size(max=80) String item_id,
                               @Size(max=80) String sku, @Size(max=80) String return_line_id,
                               Long amount_minor, @Size(max=32) String amount, @Size(max=8) String currency) {}
    record RefundReturnLineForm(@NotBlank @Size(max=80) String return_line_id,
                                Long amount_minor, @Size(max=32) String amount, @Size(max=8) String currency) {}
    record LeaseRenewForm(@NotBlank @Size(max=120) String owner_id, long ownership_epoch, Integer lease_seconds) {}
    record LeaseTakeoverForm(@NotBlank @Size(max=120) String owner_id, @Size(max=32) String owner_type, Integer lease_seconds) {}
    record LateEvidenceForm(@NotBlank @Size(max=120) String owner_id, long ownership_epoch,
                            @NotBlank @Size(max=80) String external_refund_id, @Positive long amount_minor,
                            @NotBlank @Size(max=8) String currency, @NotBlank @Size(max=32) String status) {}

    private final Identity identity;
    private final RefundTransactions transactions;
    private final TransactionCoordinator coordinator;
    private final IntentResolver intentResolver;
    private final DistributedLeaseService leases;
    private final TransactionalOutboxService outbox;
    private final CompensationContract compensation;
    private final RecoveryInspector recovery;
    private final ReconciliationEngine reconciliation;
    private final ReconciliationEvidenceService evidenceService;
    private final RecoveryWorker worker;
    private final ManualReviewService manualReview;
    private final ProviderCapabilities providerCapabilities;
    private final TransactionFaultInjector faults;
    private final Commerce commerce;

    TransactionApi(
        Identity identity,
        RefundTransactions transactions,
        TransactionCoordinator coordinator,
        IntentResolver intentResolver,
        DistributedLeaseService leases,
        TransactionalOutboxService outbox,
        CompensationContract compensation,
        RecoveryInspector recovery,
        ReconciliationEngine reconciliation,
        ReconciliationEvidenceService evidenceService,
        RecoveryWorker worker,
        ManualReviewService manualReview,
        ProviderCapabilities providerCapabilities,
        TransactionFaultInjector faults,
        Commerce commerce
    ) {
        this.identity=identity;
        this.transactions=transactions;
        this.coordinator=coordinator;
        this.intentResolver=intentResolver;
        this.leases=leases;
        this.outbox=outbox;
        this.compensation=compensation;
        this.recovery=recovery;
        this.reconciliation=reconciliation;
        this.evidenceService=evidenceService;
        this.worker=worker;
        this.manualReview=manualReview;
        this.providerCapabilities=providerCapabilities;
        this.faults=faults;
        this.commerce=commerce;
    }

    private Identity.Actor actor(HttpServletRequest r) { return identity.require(r.getHeader("Authorization")); }
    private static String correlation(HttpServletRequest request,String name) {
        String value=request.getHeader(name);
        return value!=null && value.matches("[A-Za-z0-9_.:-]{1,128}")?value:null;
    }
    private RefundTransactions.Audit audit(HttpServletRequest r) {
        return new RefundTransactions.Audit(correlation(r,"X-Nexus-Run-Id"),correlation(r,"X-Nexus-Call-Id"),
            correlation(r,"X-Nexus-Execution-Id"),correlation(r,"X-Nexus-Trace-Id"));
    }

    @PostMapping("/intents") Object create(HttpServletRequest r,@Valid @RequestBody ProposalRef input) {
        return transactions.create(actor(r),input.proposal_id());
    }
    @PostMapping("/intents/resolve") Object resolveIntent(HttpServletRequest r,@Valid @RequestBody ResolveForm form) {
        return intentResolver.resolve(actor(r), new IntentResolver.ResolveRequest(
            form.tool_name(), form.intent_id(), form.proposal_id(), form.order_id(),
            form.item_id(), form.sku(), form.return_line_id(), form.amount_minor(),
            form.amount(), form.currency(), correlation(r, "X-Nexus-Session-Id")
        ), audit(r));
    }
    @GetMapping("/intents/{id}") Object intent(HttpServletRequest r,@PathVariable String id) {
        return transactions.find(actor(r),id);
    }
    @PostMapping("/intents/{id}/cancel") Object cancel(HttpServletRequest r,@PathVariable String id) {
        return transactions.cancel(actor(r),id);
    }
    @GetMapping("/transaction-metrics") Object metrics(HttpServletRequest r) {
        return transactions.metrics(actor(r));
    }
    @GetMapping("/orders/{id}/intents") Object intents(HttpServletRequest r,@PathVariable String id,
            @RequestParam(required=false) String status) {
        return transactions.orderIntents(actor(r),id,status);
    }
    @GetMapping("/orders/{id}/balance") Object orderBalance(HttpServletRequest r,@PathVariable String id) {
        return transactions.orderBalance(actor(r),id);
    }
    @PostMapping("/intents/{id}/execute") Object execute(HttpServletRequest r,@PathVariable String id,
            @Valid @RequestBody(required=false) IntentRef body) {
        if(body!=null && !id.equals(body.intent_id())) throw ApiError.bad("INVALID_INTENT");
        return transactions.execute(actor(r),id,audit(r));
    }
    @GetMapping("/intents/{id}/effects") Object effects(HttpServletRequest r,@PathVariable String id) {
        return transactions.effects(actor(r),id);
    }
    @GetMapping("/effects/{id}") Object effect(HttpServletRequest r,@PathVariable String id) {
        return transactions.effect(actor(r),id);
    }
    @GetMapping("/effects/{id}/attempts") Object attempts(HttpServletRequest r,@PathVariable String id) {
        return transactions.attempts(actor(r),id);
    }
    @GetMapping("/effects/{id}/evidence") Object evidence(HttpServletRequest r,@PathVariable String id) {
        var a = actor(r);
        transactions.effect(a, id);
        return Map.of("effect_id", id, "evidence", evidenceService.listByEffect(a.tenant(), id));
    }
    @GetMapping("/effects/{id}/inspection") Object inspectEffect(HttpServletRequest r,@PathVariable String id) {
        return recovery.inspectEffect(actor(r),id);
    }
    @PostMapping("/effects/{id}/recover") Object recoverEffect(HttpServletRequest r,@PathVariable String id) {
        return recovery.recover(actor(r),id,audit(r));
    }
    @PostMapping("/effects/{id}/reconcile") Object reconcileEffect(HttpServletRequest r,@PathVariable String id) {
        return reconciliation.reconcile(actor(r),id,audit(r));
    }
    @GetMapping("/effects/{id}/recovery") Object recoveryStatus(HttpServletRequest r,@PathVariable String id) {
        return reconciliation.recoveryStatus(actor(r),id);
    }
    @GetMapping("/effects/{id}/coordinate") Object inspectCoordination(HttpServletRequest r,@PathVariable String id) {
        return coordinator.inspectTransaction(actor(r),id);
    }
    @GetMapping("/effects/{id}/lease") Object getLease(HttpServletRequest r,@PathVariable String id) {
        return leases.inspect(actor(r),id);
    }
    @PostMapping("/effects/{id}/lease/renew") Object renewLease(
        HttpServletRequest r,@PathVariable String id,@Valid @RequestBody LeaseRenewForm form
    ) {
        return leases.renew(actor(r),id,form.owner_id(),form.ownership_epoch(),
            form.lease_seconds()==null?DistributedLeaseService.DEFAULT_LEASE_SECONDS:form.lease_seconds());
    }
    @PostMapping("/effects/{id}/lease/takeover") Object takeoverLease(
        HttpServletRequest r,@PathVariable String id,@Valid @RequestBody LeaseTakeoverForm form
    ) {
        return leases.takeoverExpired(actor(r),id,form.owner_id(),form.owner_type(),
            form.lease_seconds()==null?DistributedLeaseService.DEFAULT_LEASE_SECONDS:form.lease_seconds());
    }
    @PostMapping("/effects/{id}/late-evidence") Object submitLateEvidence(
        HttpServletRequest r,@PathVariable String id,@Valid @RequestBody LateEvidenceForm form
    ) {
        return leases.submitLateEvidence(actor(r),id,form.owner_id(),form.ownership_epoch(),
            form.external_refund_id(),form.amount_minor(),form.currency(),form.status());
    }
    @GetMapping("/effects/{id}/compensation") Object evaluateCompensation(HttpServletRequest r,@PathVariable String id) {
        return compensation.evaluate(actor(r),id);
    }
    @PostMapping("/effects/{id}/cancel-prepared") Object cancelPrepared(HttpServletRequest r,@PathVariable String id) {
        return coordinator.cancelPrepared(actor(r),id,audit(r));
    }
    @GetMapping("/outbox/events") Object listOutbox(HttpServletRequest r) {
        var a=actor(r);
        Identity.requireRole(a,Identity.Role.ADMIN,Identity.Role.SUPPORT_AGENT);
        return Map.of("events",outbox.listOutbox(a.tenant()));
    }
    @PostMapping("/outbox/publish") Object publishOutbox(
        HttpServletRequest r,
        @RequestParam(value="simulate_crash_before_confirm",defaultValue="false") boolean simulateCrash
    ) {
        var a=actor(r);
        Identity.requireRole(a,Identity.Role.ADMIN);
        if(simulateCrash && !faults.isEnabled()) throw ApiError.denied();
        return outbox.publishDue(a.tenant(),simulateCrash);
    }
    @GetMapping("/inbox/records") Object listInbox(HttpServletRequest r) {
        var a=actor(r);
        Identity.requireRole(a,Identity.Role.ADMIN,Identity.Role.SUPPORT_AGENT);
        return outbox.listInbox(a.tenant());
    }
    @GetMapping("/recovery/effects") Object unfinishedEffects(HttpServletRequest r) {
        return recovery.inspectUnfinished(actor(r));
    }
    @GetMapping("/recovery-jobs/{jobId}") Object recoveryJob(HttpServletRequest r,@PathVariable String jobId) {
        return worker.getJob(actor(r),jobId);
    }
    @PostMapping("/recovery-worker/run-once") Object runWorker(
        HttpServletRequest r,
        @RequestParam(value="ignore_schedule",defaultValue="false") boolean ignoreSchedule
    ) {
        return worker.runOnce(actor(r),ignoreSchedule,audit(r));
    }
    @PostMapping("/recovery-worker/stop-switch") Object stopSwitch(HttpServletRequest r,@RequestBody StopSwitchForm form) {
        Identity.requireRole(actor(r),Identity.Role.ADMIN);
        boolean active = reconciliation.setStopSwitch(form.stopped());
        return Map.of("stop_switch_active",active);
    }
    @GetMapping("/manual-reviews/{reviewId}") Object getManualReview(HttpServletRequest r,@PathVariable String reviewId) {
        return manualReview.get(actor(r),reviewId);
    }
    @PostMapping("/manual-reviews/{reviewId}/resolve") Object resolveManualReview(
        HttpServletRequest r,@PathVariable String reviewId,@Valid @RequestBody ManualResolveForm form
    ) {
        return manualReview.resolve(actor(r),reviewId,form.outcome(),form.external_refund_id(),form.note(),audit(r));
    }
    @PostMapping("/webhooks/payment-sandbox") Object paymentWebhook(HttpServletRequest r,@Valid @RequestBody WebhookForm form) {
        var a = actor(r);
        Identity.requireRole(a,Identity.Role.ADMIN,Identity.Role.SERVICE_ACCOUNT);
        return reconciliation.handleWebhook(
            a,ProviderCapabilities.PAYMENT_SANDBOX_ID,form.event_id(),form.payment_id(),
            form.merchant_reference(),form.external_refund_id(),form.amount_minor(),form.currency(),
            form.status(),audit(r)
        );
    }
    @GetMapping("/providers/{id}/capabilities") Object capabilities(HttpServletRequest r,@PathVariable String id) {
        actor(r);
        return providerCapabilities.asMap(id);
    }
    @PostMapping("/providers/{id}/capabilities/mode") Object configureCapabilityMode(
        HttpServletRequest r,@PathVariable String id,@Valid @RequestBody CapabilityModeForm form
    ) {
        Identity.requireRole(actor(r),Identity.Role.ADMIN);
        return providerCapabilities.configureMode(
            id, form.level(), form.version(),
            form.idempotency_ttl_seconds() == null ? 0L : form.idempotency_ttl_seconds(),
            form.visibility_delay_ms() == null ? 0L : form.visibility_delay_ms()
        ).toMap();
    }

    // Isolated test-only fault injection configuration (disabled unless NEXUS_TRANSACTION_FAULTS=true + ADMIN).
    @PostMapping("/transaction-faults") Object configureFault(HttpServletRequest r,@Valid @RequestBody FaultForm form) {
        Identity.requireRole(actor(r),Identity.Role.ADMIN);
        faults.configure(form.order_id(),form.point(),form.mode(),!Boolean.FALSE.equals(form.one_shot()));
        return Map.of("configured",true,"order_id",form.order_id(),"point",form.point());
    }
    @DeleteMapping("/transaction-faults") Object clearFaults(HttpServletRequest r,@RequestParam(required=false) String order_id) {
        Identity.requireRole(actor(r),Identity.Role.ADMIN);
        faults.clear(order_id);
        return Map.of("cleared",true);
    }

    @PostMapping("/transaction-tools/create_refund_proposal") Object proposalTool(HttpServletRequest r,
            @Valid @RequestBody Api.QuoteForm form) {
        return commerce.propose(actor(r),form,null);
    }
    @GetMapping("/transaction-tools/query_refund_proposal") Object getProposal(HttpServletRequest r,@RequestParam("proposal_id") String id) {
        return commerce.proposal(actor(r),id);
    }
    @PostMapping("/transaction-tools/create_refund_intent") Object intentTool(HttpServletRequest r,@Valid @RequestBody ProposalRef input) {
        return transactions.create(actor(r),input.proposal_id());
    }
    @PostMapping("/transaction-tools/execute_refund") Object executeTool(HttpServletRequest r,@Valid @RequestBody IntentRef input) {
        var actor=actor(r);
        try {
            return transactions.execute(actor,input.intent_id(),audit(r));
        } catch(ApiError error) {
            return Map.of("intent_id",input.intent_id(),"status","REJECTED",
                "external_effect_certainty","NOT_ATTEMPTED","error_code",error.code,"retry_allowed",false);
        }
    }
    @PostMapping("/transaction-tools/reconcile_transaction") Object reconcileTool(HttpServletRequest r,@Valid @RequestBody EffectRef input) {
        return reconciliation.reconcile(actor(r),input.effect_id(),audit(r));
    }
    @PostMapping("/transaction-tools/refund_order_item") Object refundOrderItemTool(HttpServletRequest r,@Valid @RequestBody RefundOrderItemForm form) {
        return intentResolver.executeViaTool(actor(r), new IntentResolver.ResolveRequest(
            "refund_order_item", null, null, form.order_id(), form.item_id(), form.sku(),
            form.return_line_id(), form.amount_minor(), form.amount(), form.currency(),
            correlation(r, "X-Nexus-Session-Id")
        ), audit(r));
    }
    @PostMapping("/transaction-tools/refund_return_line") Object refundReturnLineTool(HttpServletRequest r,@Valid @RequestBody RefundReturnLineForm form) {
        return intentResolver.executeViaTool(actor(r), new IntentResolver.ResolveRequest(
            "refund_return_line", null, null, null, null, null,
            form.return_line_id(), form.amount_minor(), form.amount(), form.currency(),
            correlation(r, "X-Nexus-Session-Id")
        ), audit(r));
    }
    @PostMapping("/transaction-tools/process_approved_refund") Object processApprovedRefundTool(HttpServletRequest r,@Valid @RequestBody ProposalRef form) {
        return coordinator.processApprovedRefund(actor(r), form.proposal_id(), correlation(r, "X-Nexus-Session-Id"), audit(r));
    }
    @GetMapping("/transaction-tools/query_recovery_status") Object recoveryStatusTool(HttpServletRequest r,@RequestParam("effect_id") String id) {
        return reconciliation.recoveryStatus(actor(r),id);
    }
    @GetMapping("/transaction-tools/query_transaction_evidence") Object evidenceTool(HttpServletRequest r,@RequestParam("effect_id") String id) {
        var a = actor(r);
        transactions.effect(a, id);
        return Map.of("effect_id", id, "evidence", evidenceService.listByEffect(a.tenant(), id));
    }
    @GetMapping("/transaction-tools/query_manual_review_status") Object manualReviewTool(HttpServletRequest r,@RequestParam("effect_id") String id) {
        var review = manualReview.findByEffect(actor(r), id);
        return review == null ? Map.of("effect_id", id, "manual_review", "NONE") : review;
    }
    @GetMapping("/transaction-tools/query_refund_status") Object statusTool(HttpServletRequest r,@RequestParam("intent_id") String id) {
        return transactions.effects(actor(r),id);
    }
    @GetMapping("/transaction-tools/query_refund_intent") Object intentStatusTool(HttpServletRequest r,@RequestParam("intent_id") String id) {
        return transactions.find(actor(r),id);
    }
    @GetMapping("/transaction-tools/query_transaction_effect") Object effectTool(HttpServletRequest r,@RequestParam("effect_id") String id) {
        return transactions.effect(actor(r),id);
    }
}
