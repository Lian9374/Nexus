package dev.nexus.commerce;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import org.springframework.core.env.Environment;
import org.springframework.stereotype.Component;

@Component
final class Identity {
    enum Role { CUSTOMER, SUPPORT_AGENT, ADMIN, SERVICE_ACCOUNT }
    record Actor(String tenant,String id,Role role,boolean transaction) {
        Actor(String tenant,String id,Role role) { this(tenant,id,role,false); }
    }

    private final Map<String,Actor> principals = new LinkedHashMap<>();
    Identity(Environment env) {
        if ("payment".equals(env.getProperty("nexus.mode"))) {
            register(env,"NEXUS_PAYMENT_TOKEN",new Actor("demo","payment-client",Role.SERVICE_ACCOUNT));
            register(env,"NEXUS_PAYMENT_OTHER_TOKEN",new Actor("other","other-payment-client",Role.SERVICE_ACCOUNT));
            register(env,"NEXUS_PAYMENT_LOOKUP_TOKEN",new Actor("demo","commerce-lookup",Role.SERVICE_ACCOUNT));
            register(env,"NEXUS_TRANSACTION_PAYMENT_TOKEN",new Actor("demo","transaction-engine",Role.SERVICE_ACCOUNT));
        } else {
            register(env,"NEXUS_ALICE_TOKEN",new Actor("demo","alice",Role.CUSTOMER));
            register(env,"NEXUS_BOB_TOKEN",new Actor("demo","bob",Role.CUSTOMER));
            register(env,"NEXUS_OTHER_TOKEN",new Actor("other","alice",Role.CUSTOMER));
            register(env,"NEXUS_SUPPORT_TOKEN",new Actor("demo","support",Role.SUPPORT_AGENT));
            register(env,"NEXUS_ADMIN_TOKEN",new Actor("demo","admin",Role.ADMIN));
            register(env,"NEXUS_HARNESS_TOKEN",new Actor("demo","alice",Role.SERVICE_ACCOUNT));
            register(env,"NEXUS_TRANSACTION_AGENT_TOKEN",new Actor("demo","alice",Role.SERVICE_ACCOUNT,true));
            register(env,"NEXUS_FINANCE_AGENT_TOKEN",new Actor("demo","finance-agent",Role.SUPPORT_AGENT,false));
            register(env,"NEXUS_AUTOMATION_WORKER_TOKEN",new Actor("demo","alice",Role.SERVICE_ACCOUNT,true));
        }
        if (principals.isEmpty()) throw new IllegalArgumentException("Configure local synthetic service tokens");
    }

    private void register(Environment env,String name,Actor actor) {
        String token=env.getProperty(name);
        if(token==null || token.isBlank()) return;
        if(token.length()<16 || principals.putIfAbsent(token,actor)!=null)
            throw new IllegalArgumentException("Local service tokens must be unique and at least 16 characters");
    }

    Actor require(String header) {
        if(header!=null && header.startsWith("Bearer ")) {
            byte[] actual=header.substring(7).getBytes(StandardCharsets.UTF_8);
            for(var entry:principals.entrySet())
                if(MessageDigest.isEqual(actual,entry.getKey().getBytes(StandardCharsets.UTF_8)))
                    return entry.getValue();
        }
        throw new ApiError(401,"ACCESS_DENIED");
    }

    static void requireRole(Actor actor,Role... roles) {
        if(Arrays.stream(roles).noneMatch(role->actor.role()==role)) throw ApiError.denied();
    }
}
