package com.kmarket.ordersservice.domain;

import java.util.Arrays;
import java.util.Map;
import java.util.Set;

public enum OrderStatus {
    PENDING("pending"),
    STOCK_RESERVED("stock_reserved"),
    PAID("paid"),
    PREPARING("preparing"),
    SHIPPED("shipped"),
    DELIVERED("delivered"),
    PAYMENT_FAILED("payment_failed"),
    CANCELLED("cancelled"),
    REJECTED("rejected");

    private final String value;

    OrderStatus(String value) {
        this.value = value;
    }

    public String value() {
        return value;
    }

    public static OrderStatus fromValue(String raw) {
        if (raw != null) {
            for (OrderStatus status : values()) {
                if (status.value.equalsIgnoreCase(raw.trim())) {
                    return status;
                }
            }
        }
        throw new IllegalArgumentException("Unknown order status: " + raw);
    }

    private static final Map<OrderStatus, Set<OrderStatus>> ALLOWED = Map.of(
            PENDING, Set.of(STOCK_RESERVED, PAYMENT_FAILED, CANCELLED, REJECTED),
            STOCK_RESERVED, Set.of(PAID, PAYMENT_FAILED, CANCELLED),
            PAID, Set.of(PREPARING, CANCELLED),
            PREPARING, Set.of(SHIPPED),
            SHIPPED, Set.of(DELIVERED));

    public boolean canTransitionTo(OrderStatus target) {
        if (this == target) {
            return true;
        }
        return ALLOWED.getOrDefault(this, Set.of()).contains(target);
    }

    public static String knownValues() {
        return Arrays.stream(values()).map(OrderStatus::value).reduce((a, b) -> a + ", " + b).orElse("");
    }
}
