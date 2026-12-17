package dev.nexus.commerce;

import java.sql.Timestamp;
import java.time.Instant;
import java.util.Map;
import java.util.Optional;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

@Component
@ConditionalOnProperty(name="nexus.mode",havingValue="commerce",matchIfMissing=true)
final class FixturePolicyProvider implements PolicyRetrievalPort {
    private final JdbcTemplate db;
    FixturePolicyProvider(JdbcTemplate db) { this.db=db; }

    public Optional<Map<String,Object>> find(String tenant,String category,Instant at) {
        Timestamp instant=Timestamp.from(at);
        return db.queryForList("""
            SELECT * FROM policies WHERE tenant=? AND category=? AND status='ACTIVE'
            AND effective_from<=? AND (effective_to IS NULL OR effective_to>?)
            ORDER BY effective_from DESC LIMIT 1
            """,tenant,category,instant,instant).stream().findFirst();
    }
}
