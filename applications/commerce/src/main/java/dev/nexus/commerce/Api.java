package dev.nexus.commerce;

import java.time.Instant;
import java.util.Map;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import jakarta.validation.constraints.*;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/v1")
@ConditionalOnProperty(name="nexus.mode",havingValue="commerce",matchIfMissing=true)
class Api {
    record QuoteForm(@NotBlank @Size(max=80) String orderId,@Size(max=80) String sku,
        @Size(max=80) String itemId,@Size(max=80) String returnId,@Positive Integer quantity) {
        @AssertTrue public boolean isExactlyOneItemSelector() { return (sku==null)!=(itemId==null); }
    }
    record Transition(@NotBlank String status,@Positive long version,@PositiveOrZero Integer acceptedQuantity) {}
    record ReturnForm(@NotBlank @Size(max=80) String sku,@Positive int quantity,
                      @NotBlank @Size(max=500) String reason) {}
    record PolicyForm(@NotBlank @Size(max=80) String id,@NotBlank @Size(max=80) String version,
        @NotBlank @Size(max=80) String category,@NotNull Instant effectiveFrom,Instant effectiveTo,
        @NotBlank @Size(max=4000) String content,@Min(1) @Max(365) int returnDays,
        boolean partialAllowed,@Positive long capMinor,@NotBlank @Size(max=500) String sourceRef) {}
    private final Identity identity;
    private final Commerce commerce;
    Api(Identity identity,Commerce commerce) { this.identity=identity; this.commerce=commerce; }
    private Identity.Actor actor(HttpServletRequest request) { return identity.require(request.getHeader("Authorization")); }

    @GetMapping("/orders") Object orders(HttpServletRequest r) { return Map.of("orders",commerce.orders(actor(r))); }
    @GetMapping("/orders/{id}") Object order(HttpServletRequest r,@PathVariable String id) { return commerce.order(actor(r),id); }
    @GetMapping("/orders/{id}/items") Object items(HttpServletRequest r,@PathVariable String id) { return Map.of("items",commerce.items(actor(r),id)); }
    @GetMapping("/orders/{id}/refunds") Object refunds(HttpServletRequest r,@PathVariable String id) { return commerce.history(actor(r),id).getFirst(); }
    @GetMapping("/orders/{id}/returns") Object returns(HttpServletRequest r,@PathVariable String id) { return Map.of("returns",commerce.returns(actor(r),id)); }
    @PostMapping("/orders/{id}/returns") @ResponseStatus(HttpStatus.CREATED)
    Object createReturn(HttpServletRequest r,@PathVariable String id,@Valid @RequestBody ReturnForm form) {
        return commerce.createReturn(actor(r),id,form);
    }
    @GetMapping("/returns/{id}") Object returned(HttpServletRequest r,@PathVariable String id) { return commerce.returned(actor(r),id); }
    @GetMapping("/warehouse/receipts/{id}") Object receipt(HttpServletRequest r,@PathVariable String id) { return commerce.receipt(actor(r),id); }
    @PostMapping("/returns/{id}/transition") Object transition(HttpServletRequest r,@PathVariable String id,@Valid @RequestBody Transition t) {
        return commerce.transition(actor(r),id,t.status(),t.version(),t.acceptedQuantity());
    }
    @GetMapping("/policies") Object policy(HttpServletRequest r,@RequestParam String orderId,@RequestParam String sku) {
        return commerce.policy(actor(r),orderId,sku);
    }
    @PostMapping("/policies") @ResponseStatus(HttpStatus.CREATED)
    void policy(HttpServletRequest r,@Valid @RequestBody PolicyForm p) { commerce.createPolicy(actor(r),p); }
    @PostMapping("/refunds/quote") Object quote(HttpServletRequest r,@Valid @RequestBody QuoteForm q) { return commerce.quote(actor(r),q); }
    @PostMapping("/refund-proposals") @ResponseStatus(HttpStatus.CREATED)
    Object create(HttpServletRequest r,@Valid @RequestBody QuoteForm q) { return commerce.propose(actor(r),q,null); }
    @PostMapping("/refund-proposals/{id}/replace") @ResponseStatus(HttpStatus.CREATED)
    Object replace(HttpServletRequest r,@PathVariable String id,@Valid @RequestBody QuoteForm q) { return commerce.propose(actor(r),q,id); }
    @GetMapping("/refund-proposals/{id}") Object proposal(HttpServletRequest r,@PathVariable String id) { return commerce.proposal(actor(r),id); }
    @GetMapping("/approvals/{id}") Object approval(HttpServletRequest r,@PathVariable String id) { return commerce.approval(actor(r),id); }
    @PostMapping("/approvals/{id}/{action}") Object decide(HttpServletRequest r,@PathVariable String id,@PathVariable String action) {
        String state=switch(action) {
            case "approve" -> "APPROVED"; case "reject" -> "REJECTED"; case "revoke" -> "REVOKED";
            default -> throw ApiError.missing("UNKNOWN_ACTION");
        };
        return commerce.decide(actor(r),id,state);
    }
}
