package dev.nexus.commerce;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@SpringBootApplication
@RestController
public class Application {
    private final JdbcTemplate db;
    public Application(JdbcTemplate db) { this.db = db; }

    public static void main(String[] args) { SpringApplication.run(Application.class, args); }

    @GetMapping("/health")
    public java.util.Map<String,String> health() {
        db.queryForObject("SELECT 1", Integer.class);
        return java.util.Map.of("status", "UP");
    }
}
