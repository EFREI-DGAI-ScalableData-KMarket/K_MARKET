package com.kmarket.ordersservice.catalog;

public record CatalogProduct(
        int productId,
        String name,
        int priceCents,
        boolean active) {
}
