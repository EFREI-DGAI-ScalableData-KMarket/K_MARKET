package com.kmarket.ordersservice.service;

public class DefaultProductNameResolver implements ProductNameResolver {
    @Override
    public String productName(int productId) {
        return "Product #" + productId;
    }
}
