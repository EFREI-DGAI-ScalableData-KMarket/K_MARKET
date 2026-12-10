package com.kmarket.ordersservice.entity;

import java.io.Serializable;
import java.time.OffsetDateTime;
import java.util.Objects;

public class OrderItemId implements Serializable {
    private Integer id;
    private OffsetDateTime orderCreatedAt;

    public OrderItemId() {
    }

    public OrderItemId(Integer id, OffsetDateTime orderCreatedAt) {
        this.id = id;
        this.orderCreatedAt = orderCreatedAt;
    }

    @Override
    public boolean equals(Object o) {
        if (this == o) {
            return true;
        }
        if (!(o instanceof OrderItemId other)) {
            return false;
        }
        return Objects.equals(id, other.id) && Objects.equals(orderCreatedAt, other.orderCreatedAt);
    }

    @Override
    public int hashCode() {
        return Objects.hash(id, orderCreatedAt);
    }
}
