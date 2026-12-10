package com.kmarket.ordersservice.dto;

import com.fasterxml.jackson.annotation.JsonProperty;

import java.time.OffsetDateTime;
import java.util.List;

public record OrderDetailResponse(
        Integer id,
        @JsonProperty("customer_id") Integer customerId,
        String status,
        @JsonProperty("total_cents") Integer totalCents,
        @JsonProperty("created_at") OffsetDateTime createdAt,
        @JsonProperty("updated_at") OffsetDateTime updatedAt,
        Customer customer,
        List<Item> items) {
    public record Customer(
            Integer id,
            String name,
            String email) {
    }

    public record Item(
            @JsonProperty("product_id") Integer productId,
            @JsonProperty("product_name") String productName,
            Integer quantity,
            @JsonProperty("unit_price_cents") Integer unitPriceCents,
            @JsonProperty("line_total_cents") Integer lineTotalCents) {
    }
}
