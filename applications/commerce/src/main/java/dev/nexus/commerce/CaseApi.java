package dev.nexus.commerce;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Pattern;
import java.util.Map;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/v1")
@ConditionalOnProperty(name="nexus.mode",havingValue="commerce",matchIfMissing=true)
class CaseApi {
    record RunLink(@Pattern(regexp="session-[a-f0-9]{32}") String session_ref,
                   @Pattern(regexp="run-[a-f0-9]{32}") String run_ref) {}
    private final Identity identity;
    private final CommerceCases cases;
    CaseApi(Identity identity,CommerceCases cases) { this.identity=identity; this.cases=cases; }
    private Identity.Actor actor(HttpServletRequest request) {
        return identity.require(request.getHeader("Authorization"));
    }
    @PostMapping("/cases")
    Object create(HttpServletRequest request,@Valid @RequestBody Api.QuoteForm form) {
        return cases.create(actor(request),form,request.getHeader("X-Nexus-Session-Id"),
            request.getHeader("X-Nexus-Run-Id"),request.getHeader("X-Nexus-Call-Id"));
    }
    @GetMapping("/cases")
    Object list(HttpServletRequest request) { return Map.of("cases",cases.list(actor(request))); }
    @GetMapping("/cases/{id}")
    Object get(HttpServletRequest request,@PathVariable String id) { return cases.get(actor(request),id); }
    @GetMapping("/cases/{id}/timeline")
    Object timeline(HttpServletRequest request,@PathVariable String id) {
        return cases.timeline(actor(request),id);
    }
    @PostMapping("/cases/{id}/runs")
    Object link(HttpServletRequest request,@PathVariable String id,@Valid @RequestBody RunLink body) {
        return cases.link(actor(request),id,body.session_ref(),body.run_ref());
    }
    @PostMapping("/cases/{id}/intent")
    Object intent(HttpServletRequest request,@PathVariable String id) {
        return cases.intent(actor(request),id);
    }
}
