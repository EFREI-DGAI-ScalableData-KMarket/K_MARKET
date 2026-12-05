package com.kmarket.ordersservice.event;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.kmarket.ordersservice.domain.OrderStatus;
import com.kmarket.ordersservice.service.OrderService;
import lombok.RequiredArgsConstructor;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;

/**
 * Follows the shipments of stock-service ({@code inventory.shipment-status-changed}) and moves
 * each order along with its shipment: {@code shipped}, then {@code delivered}. This is what the
 * customer sees in « Mes commandes ».
 *
 * <p>Events are keyed by {@code warehouse_id}, so all the events of one shipment land on the same
 * partition, in order. Delivery is at least once and the seed republishes the current status of
 * its shipments: {@link OrderService#applyShipmentStatus} is idempotent, so a replay changes
 * nothing. A malformed event is logged and skipped; a database error is retried by the
 * container's error handler ({@code KafkaConsumerConfig}).</p>
 *
 * <p>Disabled with {@code orders.shipment-listener.enabled=false}.</p>
 */
@Component
@ConditionalOnProperty(name = "orders.shipment-listener.enabled", havingValue = "true", matchIfMissing = true)
@RequiredArgsConstructor
public class ShipmentStatusListener {

    public static final String TOPIC = "inventory.shipment-status-changed";

    private static final Logger log = LoggerFactory.getLogger(ShipmentStatusListener.class);
    private static final ObjectMapper MAPPER = new ObjectMapper();

    private final OrderService orderService;

    @KafkaListener(topics = TOPIC, groupId = "${orders.shipment-listener.group-id:orders-service-shipments}")
    public void onMessage(String payload) {
        JsonNode event;
        try {
            event = MAPPER.readTree(payload);
        } catch (Exception ex) {
            log.warn("Unreadable shipment event skipped: {}", ex.getMessage());
            return;
        }
        handle(event);
    }

    /** Applies one decoded event (package-private for unit tests). */
    void handle(JsonNode event) {
        if (!"shipment_status_changed".equals(event.path("event_type").asText())) {
            return;
        }
        int orderId = event.path("order_id").asInt(0);
        String status = event.path("status").asText("");
        OrderStatus target = switch (status) {
            case "shipped" -> OrderStatus.SHIPPED;
            case "delivered" -> OrderStatus.DELIVERED;
            default -> null;                 // preparing: the order is already 'preparing' (PATCH /orders)
        };
        if (orderId <= 0 || target == null) {
            if (!"preparing".equals(status)) {
                log.warn("Shipment event skipped (order_id={}, status={}, event_id={})",
                        orderId, status, event.path("event_id").asText());
            }
            return;
        }
        if (orderService.applyShipmentStatus(orderId, target)) {
            log.info("Order {} is now '{}' (shipment {}, event {})", orderId, target.value(),
                    event.path("shipment_id").asText(), event.path("event_id").asText());
        }
    }
}
