
package com.kmarket.ordersservice.batch;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.kmarket.ordersservice.metrics.TaskHeartbeat;
import io.minio.MinioClient;
import io.minio.PutObjectArgs;
import io.minio.UploadObjectArgs;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowCallbackHandler;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.ResultSetMetaData;
import java.sql.Timestamp;
import java.time.Instant;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.atomic.AtomicLong;
import java.io.IOException;
import java.io.UncheckedIOException;

@Component
@RequiredArgsConstructor
@Slf4j
@ConditionalOnProperty(
        name = "batch.export.enabled",
        havingValue = "true"
)
public class OrdersRawExportJob {
    private final JdbcTemplate jdbcTemplate;
    private final MinioClient minioClient;
    private final ObjectMapper objectMapper;
    private final TaskHeartbeat heartbeat;

    @Value("${minio.bucket:kmarket-lake}")
    private String bucket;

    @EventListener(ApplicationReadyEvent.class)
    // Rattrapage : une machine éteinte à 2 h (Codespace) raterait l'export de la nuit.
    // Fil séparé : sans MinIO (CI, make up), le démarrage n'est pas bloqué.
    public void exportOnStartup() {
        Thread thread = new Thread(() -> {
            try {
                exportOrders();
            } catch (Exception e) {
                log.warn("Export de rattrapage au démarrage impossible (MinIO injoignable ?) : {}", e.getMessage());
            }
        }, "orders-export-startup");
        thread.setDaemon(true);
        thread.start();
    }

    @Scheduled(
            cron = "${batch.export.cron:0 */10 * * * *}",
            zone = "UTC"
    )
    public void exportOrders() throws Exception {
        Instant startedAt = Instant.now();

        String date = startedAt
                .atZone(ZoneOffset.UTC)
                .toLocalDate()
                .toString();

        String runId = DateTimeFormatter
                .ofPattern("yyyyMMdd'T'HHmmssSSS'Z'")
                .withZone(ZoneOffset.UTC)
                .format(startedAt);

        log.info(
                "Début de l'export raw des commandes : runId={}",
                runId
        );

        long ordersCount = exportTable(
                "orders",
                """
                SELECT *
                FROM orders.orders
                ORDER BY id
                """,
                date,
                runId
        );

        long itemsCount = exportTable(
                "order_items",
                """
                SELECT *
                FROM orders.order_items
                ORDER BY id
                """,
                date,
                runId
        );

        // email exporté pour être pseudonymisé en staging
        long customersCount = exportTable(
                "customers",
                """
                SELECT id, name, email, created_at
                FROM orders.customers
                ORDER BY id
                """,
                date,
                runId
        );

        writeManifest(date, runId, ordersCount, itemsCount, customersCount);

        heartbeat.success("orders_export");
        log.info(
                "Export raw des commandes terminé : runId={}, commandes={}, lignes={}, clients={}",
                runId,
                ordersCount,
                itemsCount,
                customersCount
        );
    }

    private void writeManifest(
            String date,
            String runId,
            long ordersCount,
            long itemsCount,
            long customersCount
    ) throws Exception {
        Map<String, Object> manifest = new LinkedHashMap<>();
        manifest.put("run_id", runId);
        manifest.put("snapshot_date", date);
        manifest.put("completed_at", Instant.now().toString());
        manifest.put("datasets", Map.of(
                "orders", ordersCount,
                "order_items", itemsCount,
                "customers", customersCount
        ));
        manifest.put("status", "complete");

        String manifestJson = objectMapper.writeValueAsString(manifest);
        byte[] manifestBytes = manifestJson.getBytes(StandardCharsets.UTF_8);

        String manifestPath = "raw/orders/_manifests/snapshot_date=" + date
                + "/run_" + runId + ".json";

        minioClient.putObject(
                PutObjectArgs.builder()
                        .bucket(bucket)
                        .object(manifestPath)
                        .stream(new ByteArrayInputStream(manifestBytes), manifestBytes.length, -1)
                        .contentType("application/json")
                        .build()
        );

        log.info("Manifeste écrit : {}/{}", bucket, manifestPath);
    }

    private long exportTable(
            String dataset,
            String sql,
            String date,
            String runId
    ) throws Exception {
        String objectName = "raw/orders/"
                + dataset
                + "/snapshot_date=" + date
                + "/run_" + runId + ".jsonl";

        Path tempFile = Files.createTempFile(
                dataset + "-raw-",
                ".jsonl"
        );

        AtomicLong count = new AtomicLong();

        try {
            try (var writer = Files.newBufferedWriter(tempFile)) {
                jdbcTemplate.query(sql, (RowCallbackHandler) rs -> {
                    try {
                        Map<String, Object> record =
                                new LinkedHashMap<>();

                        ResultSetMetaData metadata =
                                rs.getMetaData();

                        for (int i = 1;
                             i <= metadata.getColumnCount();
                             i++) {
                            String column =
                                    metadata.getColumnLabel(i);

                            Object value =
                                    rs.getObject(i);

                            if (value instanceof Timestamp ts) {
                                value = ts.toInstant().toString();
                            } else if (value instanceof java.sql.Date d) {
                                value = d.toLocalDate().toString();
                            } else if (value instanceof java.sql.Time t) {
                                value = t.toLocalTime().toString();
                            }

                            record.put(column, value);
                        }

                        writer.write(
                                objectMapper.writeValueAsString(record)
                        );
                        writer.newLine();

                        count.incrementAndGet();
                    } catch (IOException ex) {
                        throw new UncheckedIOException(ex);
                    }
                });
            }

            log.info(
                    "Jeu extrait : dataset={} lignes={}",
                    dataset,
                    count.get()
            );

            minioClient.uploadObject(
                    UploadObjectArgs.builder()
                            .bucket(bucket)
                            .object(objectName)
                            .filename(tempFile.toString())
                            .contentType("application/x-ndjson")
                            .build()
            );

            log.info(
                    "Export raw terminé : dataset={}, lignes={}, objet={}/{}",
                    dataset,
                    count.get(),
                    bucket,
                    objectName
            );

            return count.get();
        } finally {
            Files.deleteIfExists(tempFile);
        }
    }
}
