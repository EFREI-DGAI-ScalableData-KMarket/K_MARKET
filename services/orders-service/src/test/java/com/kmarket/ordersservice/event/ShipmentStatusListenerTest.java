package com.kmarket.ordersservice.event;

import com.kmarket.ordersservice.domain.OrderStatus;
import com.kmarket.ordersservice.service.OrderService;
import org.junit.jupiter.api.Test;

import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;

/** Decoding of {@code inventory.shipment-status-changed} events (format: contracts/kafka-events-inventory.md). */
class ShipmentStatusListenerTest {

    private final OrderService orderService = mock(OrderService.class);
    private final ShipmentStatusListener listener = new ShipmentStatusListener(orderService);

    private static String event(String status) {
        return "{\"event_id\":\"e1\",\"event_type\":\"shipment_status_changed\",\"occurred_at\":\"2026-12-01T10:00:00+00:00\","
                + "\"warehouse_id\":1,\"shipment_id\":42,\"order_id\":1234,\"status\":\"" + status + "\","
                + "\"previous_status\":null}";
    }

    @Test
    void shippedAndDelivered_moveTheOrder() {
        listener.onMessage(event("shipped"));
        listener.onMessage(event("delivered"));
        verify(orderService).applyShipmentStatus(1234, OrderStatus.SHIPPED);
        verify(orderService).applyShipmentStatus(1234, OrderStatus.DELIVERED);
    }

    @Test
    void preparing_otherEvents_andMalformedPayloads_areSkipped() {
        listener.onMessage(event("preparing"));
        listener.onMessage(event("lost"));
        listener.onMessage("{\"event_type\":\"stock_changed\",\"order_id\":1234,\"status\":\"shipped\"}");
        listener.onMessage("{\"event_type\":\"shipment_status_changed\",\"status\":\"shipped\"}");   // no order_id
        listener.onMessage("not json");
        verify(orderService, never()).applyShipmentStatus(anyInt(), any());
    }
}
