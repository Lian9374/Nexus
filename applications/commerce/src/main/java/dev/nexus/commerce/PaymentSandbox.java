package dev.nexus.commerce;

import java.util.*;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import jakarta.validation.constraints.*;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.*;

@Service
@ConditionalOnProperty(name="nexus.mode",havingValue="payment")
class PaymentSandbox {
    record RefundForm(@Positive long amountMinor,@Pattern(regexp="[A-Z]{3}") @NotNull String currency,
        @NotBlank @Size(max=120) String merchantReference) {}
    private final JdbcTemplate db;
    PaymentSandbox(JdbcTemplate db) { this.db=db; }
    private Map<String,Object> first(String code,String sql,Object... args) {
        return db.queryForList(sql,args).stream().findFirst().orElseThrow(()->ApiError.missing(code));
    }
    Map<String,Object> payment(String tenant,String id) {
        return first("PAYMENT_NOT_FOUND","SELECT * FROM payments WHERE tenant=? AND id=?",tenant,id);
    }
    Map<String,Object> refund(String tenant,String id) {
        return first("REFUND_NOT_FOUND","SELECT * FROM refunds WHERE tenant=? AND id=?",tenant,id);
    }
    List<Map<String,Object>> byMerchant(String tenant,String ref) {
        return db.queryForList("SELECT * FROM refunds WHERE tenant=? AND merchant_reference=? ORDER BY created_at,id LIMIT 100",tenant,ref);
    }

    @Transactional
    public Map<String,Object> submit(String tenant,String id,String key,RefundForm input) {
        var payment=first("PAYMENT_NOT_FOUND","SELECT * FROM payments WHERE tenant=? AND id=? FOR UPDATE",tenant,id);
        var existing=db.queryForList("SELECT * FROM refunds WHERE tenant=? AND payment_id=? AND idempotency_key=?",tenant,id,key);
        if(!existing.isEmpty()) {
            var row=existing.getFirst();
            if(!row.get("currency").equals(input.currency()) || !row.get("merchant_reference").equals(input.merchantReference())
                    || ((Number)row.get("amount_minor")).longValue()!=input.amountMinor())
                throw ApiError.conflict("IDEMPOTENCY_CONFLICT");
            return row;
        }
        if(!Set.of("PAID","PARTIALLY_REFUNDED").contains(payment.get("status")))
            throw ApiError.bad("INVALID_PAYMENT_STATE");
        if(!payment.get("currency").equals(input.currency())) throw ApiError.bad("INVALID_CURRENCY");
        long original=((Number)payment.get("original_minor")).longValue();
        long refunded=((Number)payment.get("refunded_minor")).longValue();
        if(input.amountMinor()<=0 || input.amountMinor()>original-refunded) throw ApiError.bad("REFUND_AMOUNT_EXCEEDED");
        long total=refunded+input.amountMinor();
        String refund=UUID.randomUUID().toString();
        db.update("INSERT INTO refunds(tenant,id,payment_id,merchant_reference,amount_minor,currency,status,idempotency_key) VALUES (?,?,?,?,?,?,'COMPLETED',?)",
                tenant,refund,id,input.merchantReference(),input.amountMinor(),input.currency(),key);
        db.update("UPDATE payments SET refunded_minor=?, status=? WHERE tenant=? AND id=?",total,total==original?"REFUNDED":"PARTIALLY_REFUNDED",tenant,id);
        return refund(tenant,refund);
    }
}

@RestController
@RequestMapping("/api/v1")
@ConditionalOnProperty(name="nexus.mode",havingValue="payment")
class PaymentApi {
    private final Identity identity;
    private final PaymentSandbox sandbox;
    private final boolean faultEnabled;
    PaymentApi(Identity identity,PaymentSandbox sandbox,@Value("${NEXUS_PAYMENT_FAULTS:false}") boolean faultEnabled) {
        this.identity=identity;this.sandbox=sandbox;this.faultEnabled=faultEnabled;
    }
    private String tenant(HttpServletRequest r) {
        var actor=identity.require(r.getHeader("Authorization"));
        Identity.requireRole(actor,Identity.Role.SERVICE_ACCOUNT);
        return actor.tenant();
    }
    @GetMapping("/payments/{id}") Object payment(HttpServletRequest r,@PathVariable String id) {
        return sandbox.payment(tenant(r),id);
    }
    @GetMapping("/refunds/{id}") Object refund(HttpServletRequest r,@PathVariable String id) {
        return sandbox.refund(tenant(r),id);
    }
    @GetMapping("/refunds") Object refunds(HttpServletRequest r,@RequestParam("merchant_reference") String ref) {
        return Map.of("refunds",sandbox.byMerchant(tenant(r),ref));
    }
    @PostMapping("/payments/{id}/refunds") Object submit(HttpServletRequest r,@PathVariable String id,
        @RequestHeader("Idempotency-Key") String key,@RequestHeader(value="X-Fixture-Fault",required=false) String fault,
        @Valid @RequestBody PaymentSandbox.RefundForm input) {
        String tenant=tenant(r);
        if("commerce-lookup".equals(identity.require(r.getHeader("Authorization")).id()))
            throw ApiError.denied();
        if(!key.matches("[A-Za-z0-9._:-]{1,120}")) throw ApiError.bad("INVALID_IDEMPOTENCY_KEY");
        if(fault!=null && !faultEnabled) throw ApiError.denied();
        if("before_commit".equals(fault)) throw new ApiError(503,"FIXTURE_BEFORE_COMMIT");
        var result=sandbox.submit(tenant,id,key,input);
        if("after_commit".equals(fault)) throw new ApiError(503,"FIXTURE_AFTER_COMMIT");
        return result;
    }
}
