package dev.nexus.commerce;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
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
    record FaultForm(@NotBlank @Size(max=80) String order_id, @NotBlank @Size(max=16) String point,
                     @Size(max=16) String mode, Boolean one_shot) {}

    private final Identity identity;
    private final RefundTransactions transactions;
    private final RecoveryInspector recovery;
    private final ProviderCapabilities providerCapabilities;
    private final TransactionFaultInjector faults;
    private final Commerce commerce;

    TransactionApi(
        Identity identity,
        RefundTransactions transactions,
        RecoveryInspector recovery,
        ProviderCapabilities providerCapabilities,
        TransactionFaultInjector faults,
        Commerce commerce
    ) {
        this.identity=identity;
        this.transactions=transactions;
        this.recovery=recovery;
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
    @GetMapping("/effects/{id}/inspection") Object inspectEffect(HttpServletRequest r,@PathVariable String id) {
        return recovery.inspectEffect(actor(r),id);
    }
    @PostMapping("/effects/{id}/recover") Object recoverEffect(HttpServletRequest r,@PathVariable String id) {
        return recovery.recover(actor(r),id,audit(r));
    }
    @GetMapping("/recovery/effects") Object unfinishedEffects(HttpServletRequest r) {
        return recovery.inspectUnfinished(actor(r));
    }
    @GetMapping("/providers/{id}/capabilities") Object capabilities(HttpServletRequest r,@PathVariable String id) {
        actor(r);
        return providerCapabilities.asMap(id);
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
