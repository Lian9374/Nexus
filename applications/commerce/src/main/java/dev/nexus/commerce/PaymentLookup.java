package dev.nexus.commerce;

import java.io.IOException;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.core.env.Environment;
import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.*;

@RestController
@ConditionalOnProperty(name="nexus.mode",havingValue="commerce",matchIfMissing=true)
class PaymentLookup {
    private final Identity identity;
    private final String origin;
    private final String token;
    private final HttpClient client=HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2))
        .followRedirects(HttpClient.Redirect.NEVER).build();
    PaymentLookup(Identity identity,Environment environment) {
        this.identity=identity;
        this.origin=environment.getProperty("NEXUS_PAYMENT_LOOKUP_ORIGIN","");
        this.token=environment.getProperty("NEXUS_PAYMENT_LOOKUP_TOKEN","");
        if(!origin.isEmpty()) {
            URI uri=URI.create(origin);
            if(uri.getHost()==null || uri.getRawUserInfo()!=null || !uri.getRawPath().isEmpty()
                    || uri.getRawQuery()!=null || uri.getRawFragment()!=null
                    || !("http".equals(uri.getScheme()) || "https".equals(uri.getScheme())) || token.length()<16)
                throw new IllegalArgumentException("Invalid sandbox lookup configuration");
        }
    }

    @GetMapping(value="/api/v1/payment-reconciliation",produces=MediaType.APPLICATION_JSON_VALUE)
    String lookup(HttpServletRequest request,@RequestParam("merchant_reference") String reference) {
        var actor=identity.require(request.getHeader("Authorization"));
        Identity.requireRole(actor,Identity.Role.ADMIN);
        // This sandbox credential is bound to the demo tenant.
        if(!"demo".equals(actor.tenant())) throw ApiError.denied();
        if(origin.isEmpty()) throw new ApiError(503,"PAYMENT_LOOKUP_DISABLED");
        if(!reference.matches("[A-Za-z0-9._:-]{1,120}")) throw ApiError.bad("INVALID_REQUEST");
        URI uri=URI.create(origin+"/api/v1/refunds?merchant_reference="+
                           URLEncoder.encode(reference,StandardCharsets.UTF_8));
        var outgoing=HttpRequest.newBuilder(uri).timeout(Duration.ofSeconds(3))
            .header("Authorization","Bearer "+token).GET().build();
        try {
            var response=client.send(outgoing,HttpResponse.BodyHandlers.ofString());
            if(response.statusCode()!=200) throw new ApiError(502,"PAYMENT_LOOKUP_FAILED");
            return response.body();
        } catch(IOException failure) {
            throw new ApiError(502,"PAYMENT_LOOKUP_FAILED");
        } catch(InterruptedException failure) {
            Thread.currentThread().interrupt();
            throw new ApiError(502,"PAYMENT_LOOKUP_FAILED");
        }
    }
}
