package dev.nexus.commerce;

import java.time.Instant;
import java.util.Optional;
import java.util.Map;

interface PolicyRetrievalPort {
    Optional<Map<String,Object>> find(String tenant,String category,Instant at);
}
