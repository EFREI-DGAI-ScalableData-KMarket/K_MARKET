package com.kmarket.ordersservice.event;

import com.fasterxml.jackson.core.JsonProcessingException;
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
        } catch (JsonProcessingException | IllegalArgumentException ex) {
            log.warn("Événement d'expédition illisible ignoré : {}", ex.getMessage());
            return;
        }
        handle(event);
    }

    void handle(JsonNode event) {
        if (!"shipment_status_changed".equals(event.path("event_type").asText())) {
            return;
        }
        int orderId = event.path("order_id").asInt(0);
        String status = event.path("status").asText("");
        OrderStatus target = switch (status) {
            case "shipped" -> OrderStatus.SHIPPED;
            case "delivered" -> OrderStatus.DELIVERED;
            default -> null;
        };
        if (orderId <= 0 || target == null) {
            if (!"preparing".equals(status)) {
                log.warn("Événement d'expédition ignoré (order_id={}, statut={}, event_id={})",
                        orderId, status, event.path("event_id").asText());
            }
            return;
        }
        if (orderService.applyShipmentStatus(orderId, target)) {
            log.info("Commande {} désormais '{}' (expédition {}, événement {})", orderId, target.value(),
                    event.path("shipment_id").asText(), event.path("event_id").asText());
        }
    }
}
