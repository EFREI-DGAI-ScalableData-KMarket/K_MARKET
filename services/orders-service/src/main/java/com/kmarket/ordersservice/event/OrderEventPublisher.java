package com.kmarket.ordersservice.event;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.kmarket.ordersservice.entity.OutboxEvent;
import com.kmarket.ordersservice.repository.OutboxEventRepository;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Component;

@Component
@RequiredArgsConstructor
public class OrderEventPublisher {
    public static final String ORDERS_TOPIC = "orders.events";

    private final OutboxEventRepository outboxEventRepository;
    private final ObjectMapper objectMapper;

    public void publish(OrderEvent event) {
        String payload;
        try {
            payload = objectMapper.writeValueAsString(event);
        } catch (JsonProcessingException ex) {
            throw new IllegalStateException("Unable to serialize order event " + event.eventId(), ex);
        }
        outboxEventRepository.save(
                new OutboxEvent(ORDERS_TOPIC, String.valueOf(event.orderId()), payload));
    }
}
