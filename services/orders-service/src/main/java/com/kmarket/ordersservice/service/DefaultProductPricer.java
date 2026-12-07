package com.kmarket.ordersservice.service;

public class DefaultProductPricer implements ProductPricer {
    private static final int BASE_CENTS = 500;

    @Override
    public Integer unitPriceCents(int productId) {
        if (productId <= 0) {
            return null;
        }
        return BASE_CENTS + Math.floorMod(productId * 37, 10_000);
    }
}

