package com.kmarket.ordersservice.client;

import com.kmarket.ordersservice.entity.OrderItem;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.util.List;

public class UnconfiguredStockClient implements StockClient {
    private static final Logger log = LoggerFactory.getLogger(UnconfiguredStockClient.class);

    @Override
    public StockReservationOutcome reserve(int orderId, List<OrderItem> lines) {
        log.warn("Stock service is not configured (set STOCK_BASE_URL): cannot reserve order {}", orderId);
        return StockReservationOutcome.UNCERTAIN;
    }

    @Override
    public StockOperationOutcome commit(int orderId) {
        log.warn("Stock service is not configured (set STOCK_BASE_URL): cannot commit order {}", orderId);
        return StockOperationOutcome.UNCERTAIN;
    }

    @Override
    public StockOperationOutcome release(int orderId) {
        log.warn("Stock service is not configured (set STOCK_BASE_URL): cannot release order {}", orderId);
        return StockOperationOutcome.UNCERTAIN;
    }

    @Override
    public StockOperationOutcome createShipment(int orderId) {
        log.warn("Stock service is not configured (set STOCK_BASE_URL): cannot create the shipment of order {}", orderId);
        return StockOperationOutcome.UNCERTAIN;
    }
}
