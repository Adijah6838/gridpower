package com.gridpower;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.jdbc.core.JdbcTemplate;
import java.util.List;
import java.util.Map;

@SpringBootApplication
@RestController
@RequestMapping("/api/reports")
public class ReportingApplication {

    private final JdbcTemplate jdbc;

    public ReportingApplication(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public static void main(String[] args) {
        SpringApplication.run(ReportingApplication.class, args);
    }

    @GetMapping("/summary")
    public List<Map<String, Object>> summary() {
        return jdbc.queryForList(
            "SELECT r.code, r.name, " +
            "ROUND(SUM(c.kwh)/1000.0, 2) AS consumption_mwh, " +
            "ROUND((SELECT SUM(g.mwh) FROM generation_readings g WHERE g.region_id = r.id), 2) AS generation_mwh " +
            "FROM regions r " +
            "LEFT JOIN consumption_readings c ON c.region_id = r.id " +
            "GROUP BY r.id, r.code, r.name ORDER BY r.code"
        );
    }

    @GetMapping("/health")
    public Map<String, String> health() {
        return Map.of("status", "ok", "service", "gridpower-reporting");
    }
}