
package com.kmarket.ordersservice.client;

import com.kmarket.ordersservice.entity.OrderItem;
import io.github.resilience4j.bulkhead.Bulkhead;
import io.github.resilience4j.bulkhead.BulkheadConfig;
import io.github.resilience4j.circuitbreaker.CircuitBreaker;
import io.github.resilience4j.circuitbreaker.CircuitBreakerConfig;
import org.junit.jupiter.api.Test;

import java.time.Duration;
import java.util.List;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.*;

class ResilientStockClientTest {

    private final AtomicInteger reserveCalls =
            new AtomicInteger();

    // Fake Stock Service: always returns UNCERTAIN.
    private final StockClient delegate = new StockClient() {

        @Override
        public StockReservationOutcome reserve(
                int orderId,
                List<OrderItem> lines) {

            reserveCalls.incrementAndGet();
            return StockReservationOutcome.UNCERTAIN;
        }

        @Override
        public StockOperationOutcome commit(int orderId) {
            return StockOperationOutcome.UNCERTAIN;
        }

        @Override
        public StockOperationOutcome release(int orderId) {
            return StockOperationOutcome.UNCERTAIN;
        }

        @Override
        public StockOperationOutcome createShipment(int orderId) {
            return StockOperationOutcome.UNCERTAIN;
        }
    };

    private CircuitBreaker newBreaker() {
        return CircuitBreaker.of(
                "stock-test",
                CircuitBreakerConfig.custom()
                        .slidingWindowSize(2)
                        .minimumNumberOfCalls(2)
                        .failureRateThreshold(50)
                        .recordResult(result ->
                                result == StockReservationOutcome.UNCERTAIN
                                        || result == StockOperationOutcome.UNCERTAIN
                        )
                        .build()
        );
    }

    private Bulkhead newBulkhead() {
        return Bulkhead.of(
                "stock-test",
                BulkheadConfig.custom()
                        .maxConcurrentCalls(2)
                        .maxWaitDuration(Duration.ZERO)
                        .build()
        );
    }

    @Test
    void reserveMustNotRetry() {
        var client = new ResilientStockClient(
                delegate,
                newBreaker(),
                newBulkhead()
        );

        var result = client.reserve(7, List.of());

        assertEquals(
                StockReservationOutcome.UNCERTAIN,
                result
        );

        // One invocation -> only one delegate call.
        assertEquals(1, reserveCalls.get());
    }

    @Test
    void breakerOpensAndStopsCallingStock() {
        CircuitBreaker breaker = newBreaker();

        var client = new ResilientStockClient(
                delegate,
                breaker,
                newBulkhead()
        );

        // Both calls return UNCERTAIN.
        client.reserve(7, List.of());
        client.reserve(8, List.of());

        // The breaker records two technical failures.
        assertEquals(
                CircuitBreaker.State.OPEN,
                breaker.getState()
        );

        assertEquals(2, reserveCalls.get());

        // Third call: breaker OPEN -> no Stock request.
        var result = client.reserve(9, List.of());

        assertEquals(
                StockReservationOutcome.UNCERTAIN,
                result
        );

        // Still 2, not 3!
        assertEquals(2, reserveCalls.get());
    }

    @Test
    void bulkheadFullStopsCallingStock() {
        Bulkhead bulkhead = Bulkhead.of(
                "stock-small",
                BulkheadConfig.custom()
                        .maxConcurrentCalls(1)
                        .maxWaitDuration(Duration.ZERO)
                        .build()
        );

        var client = new ResilientStockClient(
                delegate,
                newBreaker(),
                bulkhead
        );

        // Occupy the only available slot.
        assertTrue(bulkhead.tryAcquirePermission());

        try {
            var result = client.reserve(7, List.of());

            assertEquals(
                    StockReservationOutcome.UNCERTAIN,
                    result
            );

            // Request never reaches Stock.
            assertEquals(0, reserveCalls.get());

        } finally {
            bulkhead.releasePermission();
        }
    }
}
