package dev.nexus.commerce;

import java.sql.Timestamp;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.atomic.AtomicReference;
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

    record SandboxConfig(String level, long visibilityDelayMs, long idempotencyTtlSeconds, int pendingQueries) {
        boolean enforcesIdempotency() {
            return "LEVEL_A".equals(level) || "LEVEL_B".equals(level);
        }
        boolean supportsQuery() {
            return "LEVEL_A".equals(level) || "LEVEL_C".equals(level);
        }
    }

    private final JdbcTemplate db;
    private final AtomicReference<SandboxConfig> config;

    PaymentSandbox(
        JdbcTemplate db,
        @Value("${NEXUS_PAYMENT_CAPABILITY_LEVEL:LEVEL_A}") String initialLevel
    ) {
        this.db=db;
        String normalized = Set.of("LEVEL_A","LEVEL_B","LEVEL_C","LEVEL_D").contains(initialLevel)
            ? initialLevel : "LEVEL_A";
        this.config = new AtomicReference<>(new SandboxConfig(normalized, 0, 0, 0));
    }

    SandboxConfig currentConfig() { return config.get(); }

    SandboxConfig updateConfig(String level, Long visibilityDelayMs, Long idempotencyTtlSeconds, Integer pendingQueries) {
        SandboxConfig prev = config.get();
        String nextLevel = (level == null || level.isBlank()) ? prev.level() : level.trim().toUpperCase();
        if (!Set.of("LEVEL_A","LEVEL_B","LEVEL_C","LEVEL_D").contains(nextLevel)) {
            throw ApiError.bad("INVALID_CAPABILITY_LEVEL");
        }
        SandboxConfig next = new SandboxConfig(
            nextLevel,
            visibilityDelayMs == null ? 0L : Math.max(0L, visibilityDelayMs),
            idempotencyTtlSeconds == null ? 0L : Math.max(0L, idempotencyTtlSeconds),
            pendingQueries == null ? 0 : Math.max(0, pendingQueries)
        );
        config.set(next);
        return next;
    }

    private Map<String,Object> first(String code,String sql,Object... args) {
        return db.queryForList(sql,args).stream().findFirst().orElseThrow(()->ApiError.missing(code));
    }

    private void requireQuerySupported() {
        if (!config.get().supportsQuery()) {
            throw new ApiError(501, "QUERY_NOT_SUPPORTED");
        }
    }

    Map<String,Object> payment(String tenant,String id) {
        return first("PAYMENT_NOT_FOUND","SELECT * FROM payments WHERE tenant=? AND id=?",tenant,id);
    }

    @Transactional
    public Map<String,Object> refund(String tenant,String id) {
        requireQuerySupported();
        var row = first("REFUND_NOT_FOUND",
            "SELECT * FROM refunds WHERE tenant=? AND id=? AND visible_after<=now()",tenant,id);
        return advancePendingIfNeeded(tenant, row);
    }

    @Transactional
    public List<Map<String,Object>> byMerchant(String tenant,String ref) {
        requireQuerySupported();
        var rows = db.queryForList(
            "SELECT * FROM refunds WHERE tenant=? AND merchant_reference=? AND visible_after<=now() ORDER BY created_at,id LIMIT 100",
            tenant,ref);
        List<Map<String,Object>> out = new ArrayList<>(rows.size());
        for (var row : rows) {
            out.add(advancePendingIfNeeded(tenant, row));
        }
        return out;
    }

    @Transactional
    public List<Map<String,Object>> byIdempotencyKey(String tenant,String key) {
        requireQuerySupported();
        var rows = db.queryForList(
            "SELECT * FROM refunds WHERE tenant=? AND idempotency_key=? AND visible_after<=now() ORDER BY created_at,id LIMIT 100",
            tenant,key);
        List<Map<String,Object>> out = new ArrayList<>(rows.size());
        for (var row : rows) {
            out.add(advancePendingIfNeeded(tenant, row));
        }
        return out;
    }

    private Map<String,Object> advancePendingIfNeeded(String tenant, Map<String,Object> row) {
        if (!"PENDING".equals(row.get("status"))) return row;
        int remaining = ((Number) row.get("pending_queries_remaining")).intValue();
        String id = Objects.toString(row.get("id"));
        if (remaining <= 1) {
            db.update("UPDATE refunds SET status='COMPLETED', pending_queries_remaining=0, completed_at=now() WHERE tenant=? AND id=?",
                tenant, id);
            return first("REFUND_NOT_FOUND", "SELECT * FROM refunds WHERE tenant=? AND id=?", tenant, id);
        }
        db.update("UPDATE refunds SET pending_queries_remaining=pending_queries_remaining-1 WHERE tenant=? AND id=?",
            tenant, id);
        return first("REFUND_NOT_FOUND", "SELECT * FROM refunds WHERE tenant=? AND id=?", tenant, id);
    }

    @Transactional
    public Map<String,Object> submit(String tenant,String id,String key,RefundForm input) {
        SandboxConfig cfg = config.get();
        var payment=first("PAYMENT_NOT_FOUND","SELECT * FROM payments WHERE tenant=? AND id=? FOR UPDATE",tenant,id);
        if (cfg.enforcesIdempotency()) {
            var existing=db.queryForList(
                "SELECT * FROM refunds WHERE tenant=? AND payment_id=? AND idempotency_key=? AND idempotency_enforced=true",
                tenant,id,key);
            if(!existing.isEmpty()) {
                var row=existing.getFirst();
                Object exp = row.get("idempotency_expires_at");
                if (exp instanceof Timestamp ts && !ts.toInstant().isAfter(Instant.now())) {
                    throw ApiError.conflict("IDEMPOTENCY_KEY_EXPIRED");
                }
                if(!row.get("currency").equals(input.currency()) || !row.get("merchant_reference").equals(input.merchantReference())
                        || ((Number)row.get("amount_minor")).longValue()!=input.amountMinor())
                    throw ApiError.conflict("IDEMPOTENCY_CONFLICT");
                return row;
            }
        }
        if(!Set.of("PAID","PARTIALLY_REFUNDED").contains(payment.get("status")))
            throw ApiError.bad("INVALID_PAYMENT_STATE");
        if(!payment.get("currency").equals(input.currency())) throw ApiError.bad("INVALID_CURRENCY");
        long original=((Number)payment.get("original_minor")).longValue();
        long refunded=((Number)payment.get("refunded_minor")).longValue();
        if(input.amountMinor()<=0 || input.amountMinor()>original-refunded) throw ApiError.bad("REFUND_AMOUNT_EXCEEDED");
        long total=refunded+input.amountMinor();
        String refund=UUID.randomUUID().toString();
        Instant now = Instant.now();
        Timestamp visibleAfter = Timestamp.from(now.plusMillis(cfg.visibilityDelayMs()));
        Timestamp idempExpires = cfg.idempotencyTtlSeconds() > 0
            ? Timestamp.from(now.plusSeconds(cfg.idempotencyTtlSeconds())) : null;
        String initialStatus = cfg.pendingQueries() > 0 ? "PENDING" : "COMPLETED";
        db.update("""
            INSERT INTO refunds(
                tenant,id,payment_id,merchant_reference,amount_minor,currency,status,
                idempotency_key,idempotency_enforced,visible_after,idempotency_expires_at,pending_queries_remaining
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            tenant,refund,id,input.merchantReference(),input.amountMinor(),input.currency(),initialStatus,
            key,cfg.enforcesIdempotency(),visibleAfter,idempExpires,cfg.pendingQueries());
        db.update("UPDATE payments SET refunded_minor=?, status=? WHERE tenant=? AND id=?",
            total,total==original?"REFUNDED":"PARTIALLY_REFUNDED",tenant,id);
        return first("REFUND_NOT_FOUND","SELECT * FROM refunds WHERE tenant=? AND id=?",tenant,refund);
    }
}

@RestController
@RequestMapping("/api/v1")
@ConditionalOnProperty(name="nexus.mode",havingValue="payment")
class PaymentApi {
    record ConfigForm(String level, Long visibility_delay_ms, Long idempotency_ttl_seconds, Integer pending_queries) {}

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
    @GetMapping("/refunds") Object refunds(
        HttpServletRequest r,
        @RequestParam(value="merchant_reference",required=false) String ref,
        @RequestParam(value="idempotency_key",required=false) String key
    ) {
        String t = tenant(r);
        if (ref != null && !ref.isBlank()) {
            return Map.of("refunds",sandbox.byMerchant(t,ref));
        }
        if (key != null && !key.isBlank()) {
            return Map.of("refunds",sandbox.byIdempotencyKey(t,key));
        }
        throw ApiError.bad("QUERY_REFERENCE_REQUIRED");
    }
    @PostMapping("/sandbox/config") Object configure(HttpServletRequest r,@RequestBody ConfigForm form) {
        tenant(r);
        if (!faultEnabled) throw ApiError.denied();
        var updated = sandbox.updateConfig(form.level(), form.visibility_delay_ms(), form.idempotency_ttl_seconds(), form.pending_queries());
        return Map.of(
            "level", updated.level(),
            "visibility_delay_ms", updated.visibilityDelayMs(),
            "idempotency_ttl_seconds", updated.idempotencyTtlSeconds(),
            "pending_queries", updated.pendingQueries()
        );
    }
    @GetMapping("/sandbox/config") Object getConfig(HttpServletRequest r) {
        tenant(r);
        var current = sandbox.currentConfig();
        return Map.of(
            "level", current.level(),
            "visibility_delay_ms", current.visibilityDelayMs(),
            "idempotency_ttl_seconds", current.idempotencyTtlSeconds(),
            "pending_queries", current.pendingQueries()
        );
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
