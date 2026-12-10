package com.kmarket.ordersservice.entity;

import java.io.Serializable;
import java.time.OffsetDateTime;

public record OrderId(Integer id, OffsetDateTime createdAt) implements Serializable {
}
