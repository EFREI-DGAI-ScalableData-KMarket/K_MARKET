
package com.kmarket.ordersservice.client;

import io.github.resilience4j.bulkhead.Bulkhead;
import io.github.resilience4j.bulkhead.BulkheadConfig;
import io.github.resilience4j.circuitbreaker.CircuitBreaker;
import io.github.resilience4j.circuitbreaker.CircuitBreakerConfig;
import org.junit.jupiter.api.Test;

import java.time.Duration;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.*;

class ResilientPaymentClientTest {

    private final AtomicInteger captureCalls = new AtomicInteger();

    private final PaymentClient delegate = new PaymentClient() {

        @Override
        public PaymentOutcome capture(
                int orderId,
                long amountCents,
                String idempotencyKey) {

            captureCalls.incrementAndGet();
            return PaymentOutcome.UNCERTAIN;
        }

        @Override
        public PaymentOutcome lookup(int orderId) {
            return PaymentOutcome.UNCERTAIN;
        }

        @Override
        public boolean refund(int orderId) {
            return false;
        }
    };

    private CircuitBreaker newBreaker() {
        return CircuitBreaker.of(
                "payment-test",
                CircuitBreakerConfig.custom()
                        .slidingWindowSize(2)
                        .minimumNumberOfCalls(2)
                        .failureRateThreshold(50)
                        .waitDurationInOpenState(Duration.ofSeconds(1))
                        .permittedNumberOfCallsInHalfOpenState(1)
                        .recordResult(
                                result -> result == PaymentOutcome.UNCERTAIN
                        )
                        .build()
        );
    }

    private Bulkhead newBulkhead() {
        return Bulkhead.of(
                "payment-test",
                BulkheadConfig.custom()
                        .maxConcurrentCalls(2)
                        .maxWaitDuration(Duration.ZERO)
                        .build()
        );
    }

    @Test
    void captureMustNotRetry() {
        var client = new ResilientPaymentClient(
                delegate,
                newBreaker(),
                newBulkhead()
        );

        var result = client.capture(7, 1000, "payment-order-7");

        assertEquals(PaymentOutcome.UNCERTAIN, result);
        assertEquals(1, captureCalls.get());
    }

    @Test
    void breakerOpensAndStopsCallingPayment() {
        CircuitBreaker breaker = newBreaker();

        var client = new ResilientPaymentClient(
                delegate,
                breaker,
                newBulkhead()
        );

        // Two unsuccessful logical calls.
        client.capture(7, 1000, "payment-order-7");
        client.capture(8, 1000, "payment-order-8");

        assertEquals(CircuitBreaker.State.OPEN, breaker.getState());
        assertEquals(2, captureCalls.get());

        // Breaker OPEN -> no third downstream call.
        var result = client.capture(9, 1000, "payment-order-9");

        assertEquals(PaymentOutcome.UNCERTAIN, result);
        assertEquals(2, captureCalls.get());
    }

    @Test
    void breakerOpenAlsoProtectsRefund() {
        CircuitBreaker breaker = newBreaker();
        breaker.transitionToOpenState();

        var client = new ResilientPaymentClient(
                delegate,
                breaker,
                newBulkhead()
        );

        assertFalse(client.refund(7));
    }
}
