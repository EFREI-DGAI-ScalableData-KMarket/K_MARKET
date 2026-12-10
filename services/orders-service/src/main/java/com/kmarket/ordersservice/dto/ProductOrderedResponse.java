package com.kmarket.ordersservice.dto;

import com.fasterxml.jackson.annotation.JsonProperty;

public record ProductOrderedResponse(
        @JsonProperty("product_id") int productId,
        boolean ordered) {
}
