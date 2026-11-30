package com.kmarket.ordersservice.dto;

import com.fasterxml.jackson.annotation.JsonProperty;

/**
 * Response of {@code GET /orders/products/{product_id}/ordered}: whether at least one order
 * line references the product. Used by catalog-service before deleting a product.
 */
public record ProductOrderedResponse(
        @JsonProperty("product_id") int productId,
        boolean ordered) {
}
