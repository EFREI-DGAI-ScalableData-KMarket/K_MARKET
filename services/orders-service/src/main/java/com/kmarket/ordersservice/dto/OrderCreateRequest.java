package com.kmarket.ordersservice.dto;

import com.fasterxml.jackson.annotation.JsonProperty;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;

import java.util.List;

public record OrderCreateRequest(
        @NotNull @JsonProperty("customer_id") Integer customerId,
        @NotEmpty @Valid List<Item> items) {
    public record Item(
            @NotNull @JsonProperty("product_id") Integer productId,
            @NotNull @Min(1) @Max(10_000) Integer quantity) {
    }
}
