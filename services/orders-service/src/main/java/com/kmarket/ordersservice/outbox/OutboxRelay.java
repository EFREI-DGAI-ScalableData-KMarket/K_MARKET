package com.kmarket.ordersservice.outbox;

import com.kmarket.ordersservice.entity.OutboxEvent;
import com.kmarket.ordersservice.repository.OutboxEventRepository;
import lombok.RequiredArgsConstructor;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.time.OffsetDateTime;
import java.util.List;
import java.util.concurrent.TimeUnit;

@Component
@ConditionalOnProperty(name = "orders.outbox.relay.enabled", havingValue = "true", matchIfMissing = true)
@RequiredArgsConstructor
public class OutboxRelay {
    private static final Logger log = LoggerFactory.getLogger(OutboxRelay.class);

    private static final int BATCH_SIZE = 200;

    private static final long SEND_TIMEOUT_SECONDS = 10;

    private final OutboxEventRepository outboxEventRepository;
    private final KafkaTemplate<String, String> kafkaTemplate;

    @Scheduled(fixedDelayString = "${orders.outbox.relay.poll-ms:1000}")
    @Transactional
    public int publishPendingBatch() {
        List<OutboxEvent> batch = outboxEventRepository.findPendingBatch(BATCH_SIZE);
        if (batch.isEmpty()) {
            return 0;
        }

        try {
            for (OutboxEvent event : batch) {
                kafkaTemplate.send(event.getTopic(), event.getEventKey(), event.getPayload())
                        // On attend l'ack du broker avant de marquer la ligne publiée.
                        .get(SEND_TIMEOUT_SECONDS, TimeUnit.SECONDS);
                event.setPublishedAt(OffsetDateTime.now());
            }
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new OutboxPublishException("Interrupted while publishing order events", ex);
        } catch (Exception ex) {
            // Kafka indisponible : rollback, le lot repart au tick suivant.
            throw new OutboxPublishException("Failed to publish order events to Kafka", ex);
        }

        outboxEventRepository.saveAll(batch);
        log.debug("{} événement(s) de commande publié(s) dans Kafka", batch.size());
        return batch.size();
    }

    static class OutboxPublishException extends RuntimeException {
        OutboxPublishException(String message, Throwable cause) {
            super(message, cause);
        }
    }
}
