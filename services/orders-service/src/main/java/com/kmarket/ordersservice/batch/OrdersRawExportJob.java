
package com.kmarket.ordersservice.batch;

import com.fasterxml.jackson.databind.ObjectMapper;
import io.minio.MinioClient;
import io.minio.UploadObjectArgs;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowCallbackHandler;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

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

    @Value("${minio.bucket:kmarket-lake}")
    private String bucket;

    /**
     * Scheduled batch:
     * PostgreSQL -> MinIO Raw
     *
     * Exports:
     * - orders.orders
     * - orders.order_items
     */
    @Scheduled(
            cron = "${batch.export.cron:0 0 2 * * *}",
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
                "Starting Orders Raw batch export: runId={}",
                runId
        );

        // 1. Export orders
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

        // 2. Export order items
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

        log.info(
                "Orders Raw batch completed: runId={}, orders={}, items={}",
                runId,
                ordersCount,
                itemsCount
        );
    }

    /**
     * Exports a PostgreSQL query result to MinIO as JSONL.
     *
     * Each record is written as one JSON line.
     * The file is uploaded only after writing succeeds.
     */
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
            // 1. Extract records from PostgreSQL
            try (var writer = Files.newBufferedWriter(tempFile)) {

                jdbcTemplate.query(sql, (RowCallbackHandler) rs -> {

                    try {
                        Map<String, Object> record =
                                new LinkedHashMap<>();

                        ResultSetMetaData metadata =
                                rs.getMetaData();

                        // Dynamically map all selected columns
                        for (int i = 1;
                             i <= metadata.getColumnCount();
                             i++) {

                            String column =
                                    metadata.getColumnLabel(i);

                            Object value =
                                    rs.getObject(i);

                            // Convert timestamps to ISO-8601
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

                    } catch (java.io.IOException ex) {
                        throw new java.io.UncheckedIOException(ex);
                    }
                });
            }

            log.info(
                    "Extracted dataset={} rows={}",
                    dataset,
                    count.get()
            );

            // 2. Upload JSONL file to MinIO
            minioClient.uploadObject(
                    UploadObjectArgs.builder()
                            .bucket(bucket)
                            .object(objectName)
                            .filename(tempFile.toString())
                            .contentType("application/x-ndjson")
                            .build()
            );

            log.info(
                    "Raw export completed: dataset={}, rows={}, object={}/{}",
                    dataset,
                    count.get(),
                    bucket,
                    objectName
            );

            return count.get();

        } finally {
            // 3. Always delete temporary file
            Files.deleteIfExists(tempFile);
        }
    }
}
