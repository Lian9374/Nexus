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
    private final Identity identity;
    private final RefundTransactions transactions;
    private final Commerce commerce;
    TransactionApi(Identity identity,RefundTransactions transactions,Commerce commerce) {
        this.identity=identity; this.transactions=transactions; this.commerce=commerce;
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
            // execute raises typed ApiError only before a durable claim; settlement errors are returned as UNKNOWN.
            return Map.of("intent_id",input.intent_id(),"status","REJECTED",
                "external_effect_certainty","NOT_ATTEMPTED","error_code",error.code,"retry_allowed",false);
        }
    }
    @GetMapping("/transaction-tools/query_refund_status") Object statusTool(HttpServletRequest r,@RequestParam("intent_id") String id) {
        return transactions.effects(actor(r),id);
    }
    @GetMapping("/transaction-tools/query_transaction_effect") Object effectTool(HttpServletRequest r,@RequestParam("effect_id") String id) {
        return transactions.effect(actor(r),id);
    }
}
