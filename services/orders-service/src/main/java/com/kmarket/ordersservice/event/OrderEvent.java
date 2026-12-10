package com.kmarket.ordersservice.event;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;

import java.time.OffsetDateTime;
import java.util.UUID;

@JsonInclude(JsonInclude.Include.ALWAYS)
public record OrderEvent(
        @JsonProperty("event_id") String eventId,
        @JsonProperty("event_type") String eventType,
        @JsonProperty("occurred_at") OffsetDateTime occurredAt,
        @JsonProperty("order_id") Integer orderId,
        @JsonProperty("customer_id") Integer customerId,
        String status,
        @JsonProperty("previous_status") String previousStatus,
        @JsonProperty("total_cents") Integer totalCents) {
    public static final String ORDER_PLACED = "order_placed";
    public static final String ORDER_STATUS_CHANGED = "order_status_changed";

    public static OrderEvent placed(Integer orderId, Integer customerId, String status, Integer totalCents) {
        return new OrderEvent(UUID.randomUUID().toString(), ORDER_PLACED,
                OffsetDateTime.now(), orderId, customerId, status, null, totalCents);
    }

    public static OrderEvent statusChanged(Integer orderId, Integer customerId,
                                           String previousStatus, String status, Integer totalCents) {
        return new OrderEvent(UUID.randomUUID().toString(), ORDER_STATUS_CHANGED,
                OffsetDateTime.now(), orderId, customerId, status, previousStatus, totalCents);
    }
}
