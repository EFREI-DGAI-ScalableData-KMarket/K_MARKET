package com.kmarket.ordersservice.client;

import com.kmarket.ordersservice.entity.OrderItem;

import java.util.List;

public interface StockClient {
    StockReservationOutcome reserve(int orderId, List<OrderItem> lines);

    StockOperationOutcome commit(int orderId);

    StockOperationOutcome release(int orderId);

    StockOperationOutcome createShipment(int orderId);
}
