package com.kmarket.ordersservice.config;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.kafka.listener.DefaultErrorHandler;
import org.springframework.util.backoff.FixedBackOff;

/**
 * Error handling of the Kafka listeners ({@link com.kmarket.ordersservice.event.ShipmentStatusListener}).
 * Spring Boot plugs this bean into its listener container factory.
 */
@Configuration
public class KafkaConsumerConfig {

    /**
     * A record that fails (e.g. database briefly unavailable) is retried 5 times, 2 s apart, then
     * logged and skipped so the partition is not blocked. Malformed events never get here: the
     * listener skips them itself.
     */
    @Bean
    public DefaultErrorHandler kafkaErrorHandler() {
        return new DefaultErrorHandler(new FixedBackOff(2_000L, 5L));
    }
}
