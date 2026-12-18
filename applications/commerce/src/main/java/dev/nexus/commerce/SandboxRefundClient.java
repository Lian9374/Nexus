package dev.nexus.commerce;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.core.env.Environment;
import org.springframework.stereotype.Component;

@Component
@ConditionalOnProperty(name="nexus.mode",havingValue="commerce",matchIfMissing=true)
final class SandboxRefundClient {
    record Receipt(String externalId,String code,boolean noEffect,boolean pending) {
        Receipt(String externalId,String code,boolean noEffect) { this(externalId,code,noEffect,false); }
    }

    record LookupRecord(
        String id,
        String tenant,
        String paymentId,
        String merchantReference,
        String idempotencyKey,
        long amountMinor,
        String currency,
        String status
    ) {}

    record LookupResult(boolean available, boolean supported, List<LookupRecord> records, String errorCode) {}

    private static final Set<String> NO_EFFECT=Set.of("REFUND_AMOUNT_EXCEEDED","INVALID_PAYMENT_STATE",
        "INVALID_CURRENCY","PAYMENT_NOT_FOUND");
    private final ObjectMapper json;
    private final ProviderCapabilities providerCapabilities;
    private final String origin;
    private final String token;
    private final String faultOrder;
    private final HttpClient client=HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2))
        .followRedirects(HttpClient.Redirect.NEVER).build();

    SandboxRefundClient(Environment env,ObjectMapper json,ProviderCapabilities providerCapabilities) {
        this.json=json;
        this.providerCapabilities=providerCapabilities;
        this.origin=env.getProperty("NEXUS_TRANSACTION_PAYMENT_ORIGIN","");
        this.token=env.getProperty("NEXUS_TRANSACTION_PAYMENT_TOKEN","");
        this.faultOrder=env.getProperty("NEXUS_TRANSACTION_TEST_LOST_ORDER","");
        if(!origin.isEmpty()) {
            URI target=URI.create(origin);
            if(target.getHost()==null || !Set.of("127.0.0.1","localhost","payment-sandbox").contains(target.getHost())
                    || !"http".equals(target.getScheme()) || target.getPort()<1 || target.getRawUserInfo()!=null
                    || !target.getRawPath().isEmpty() || target.getRawQuery()!=null || target.getRawFragment()!=null
                    || token.length()<16)
                throw new IllegalArgumentException("Transaction payment endpoint must be an explicitly credentialed local sandbox");
        }
    }
    boolean configured() { return !origin.isEmpty(); }
    ProviderCapabilities.Contract capabilities() { return providerCapabilities.get(ProviderCapabilities.PAYMENT_SANDBOX_ID); }

    Receipt refund(RefundTransactions.Claim claim) {
        return refund(claim,false);
    }

    Receipt refund(RefundTransactions.Claim claim,boolean injectAfterCommit) {
        if(!claim.payment().matches("[A-Za-z0-9_-]{1,80}"))
            return new Receipt(null,"INVALID_PAYMENT_REFERENCE",true);
        if(!matchesPayment(claim)) return new Receipt(null,"PAYMENT_VALIDATION_FAILED",true);
        try {
            var request=HttpRequest.newBuilder(URI.create(origin+"/api/v1/payments/"+claim.payment()+"/refunds"))
                .timeout(Duration.ofSeconds(5)).header("Authorization","Bearer "+token)
                .header("Content-Type","application/json").header("Idempotency-Key",claim.key());
            if(injectAfterCommit || claim.order().equals(faultOrder)) request.header("X-Fixture-Fault","after_commit");
            var body=Map.of("amountMinor",claim.amount(),"currency",claim.currency(),"merchantReference",claim.merchant());
            var response=client.send(request.POST(HttpRequest.BodyPublishers.ofByteArray(json.writeValueAsBytes(body))).build(),
                HttpResponse.BodyHandlers.ofInputStream());
            byte[] bytes;
            try(var stream=response.body()) { bytes=stream.readNBytes(32_769); }
            if(bytes.length>32_768) return new Receipt(null,"INVALID_PROVIDER_RECEIPT",false);
            JsonNode received=json.readTree(bytes);
            if(received==null || !received.isObject()) return new Receipt(null,"INVALID_PROVIDER_RECEIPT",false);
            if(response.statusCode()!=200) {
                String code=received.path("code").asText();
                if("IDEMPOTENCY_KEY_EXPIRED".equals(code)) {
                    return new Receipt(null,"IDEMPOTENCY_KEY_EXPIRED",false);
                }
                return new Receipt(null,NO_EFFECT.contains(code) && (response.statusCode()==422 || response.statusCode()==404)
                    ?code:"EXTERNAL_OUTCOME_UNKNOWN",
                    NO_EFFECT.contains(code) && (response.statusCode()==422 || response.statusCode()==404));
            }
            String id=received.path("id").asText();
            JsonNode amount=received.path("amount_minor");
            String status=received.path("status").asText();
            if(!id.matches("[0-9a-f-]{36}") || !claim.tenant().equals(received.path("tenant").asText())
                    || !claim.payment().equals(received.path("payment_id").asText())
                    || !claim.merchant().equals(received.path("merchant_reference").asText())
                    || !claim.key().equals(received.path("idempotency_key").asText())
                    || !claim.currency().equals(received.path("currency").asText())
                    || !amount.isIntegralNumber() || !amount.canConvertToLong() || amount.longValue()!=claim.amount())
                return new Receipt(null,"INVALID_PROVIDER_RECEIPT",false);
            if("PENDING".equals(status)) {
                return new Receipt(null,"PROVIDER_PENDING",false,true);
            }
            if(!"COMPLETED".equals(status)) {
                return new Receipt(null,"INVALID_PROVIDER_RECEIPT",false);
            }
            return new Receipt(id,null,false);
        } catch(InterruptedException failure) {
            Thread.currentThread().interrupt();
            return new Receipt(null,"EXTERNAL_OUTCOME_UNKNOWN",false);
        } catch(IOException failure) {
            return new Receipt(null,"EXTERNAL_OUTCOME_UNKNOWN",false);
        }
    }

    LookupResult lookupByMerchantReference(String merchantReference) {
        if (!configured()) return new LookupResult(false, false, List.of(), "PAYMENT_SANDBOX_NOT_CONFIGURED");
        String encoded = URLEncoder.encode(merchantReference, StandardCharsets.UTF_8);
        return queryRefundList(origin + "/api/v1/refunds?merchant_reference=" + encoded);
    }

    LookupResult lookupByIdempotencyKey(String idempotencyKey) {
        if (!configured()) return new LookupResult(false, false, List.of(), "PAYMENT_SANDBOX_NOT_CONFIGURED");
        String encoded = URLEncoder.encode(idempotencyKey, StandardCharsets.UTF_8);
        return queryRefundList(origin + "/api/v1/refunds?idempotency_key=" + encoded);
    }

    private LookupResult queryRefundList(String uri) {
        try {
            var request = HttpRequest.newBuilder(URI.create(uri))
                .timeout(Duration.ofSeconds(3))
                .header("Authorization", "Bearer " + token)
                .GET()
                .build();
            var response = client.send(request, HttpResponse.BodyHandlers.ofInputStream());
            byte[] bytes;
            try (var stream = response.body()) { bytes = stream.readNBytes(65_537); }
            if (response.statusCode() == 501) {
                return new LookupResult(true, false, List.of(), "QUERY_NOT_SUPPORTED");
            }
            if (response.statusCode() != 200 || bytes.length > 65_536) {
                return new LookupResult(false, true, List.of(), "PROVIDER_QUERY_FAILED");
            }
            JsonNode root = json.readTree(bytes);
            JsonNode arr = root.path("refunds");
            if (!arr.isArray()) {
                return new LookupResult(false, true, List.of(), "INVALID_PROVIDER_QUERY_RESPONSE");
            }
            List<LookupRecord> records = new ArrayList<>();
            for (JsonNode node : arr) {
                records.add(new LookupRecord(
                    node.path("id").asText(""),
                    node.path("tenant").asText(""),
                    node.path("payment_id").asText(""),
                    node.path("merchant_reference").asText(""),
                    node.path("idempotency_key").asText(""),
                    node.path("amount_minor").asLong(-1L),
                    node.path("currency").asText(""),
                    node.path("status").asText("")
                ));
            }
            return new LookupResult(true, true, records, null);
        } catch (InterruptedException failure) {
            Thread.currentThread().interrupt();
            return new LookupResult(false, true, List.of(), "PROVIDER_QUERY_INTERRUPTED");
        } catch (IOException failure) {
            return new LookupResult(false, true, List.of(), "PROVIDER_QUERY_IO_ERROR");
        }
    }

    private boolean matchesPayment(RefundTransactions.Claim claim) {
        try {
            var request=HttpRequest.newBuilder(URI.create(origin+"/api/v1/payments/"+claim.payment()))
                .timeout(Duration.ofSeconds(2)).header("Authorization","Bearer "+token).GET().build();
            var response=client.send(request,HttpResponse.BodyHandlers.ofInputStream());
            try(var body=response.body()) {
                byte[] data=body.readNBytes(32_769);
                if(response.statusCode()!=200 || data.length>32_768) return false;
                JsonNode payment=json.readTree(data);
                return payment!=null && claim.tenant().equals(payment.path("tenant").asText())
                    && claim.order().equals(payment.path("order_id").asText())
                    && claim.payment().equals(payment.path("id").asText())
                    && claim.currency().equals(payment.path("currency").asText());
            }
        } catch(InterruptedException failure) {
            Thread.currentThread().interrupt();
            return false;
        } catch(IOException failure) { return false; }
    }
}
