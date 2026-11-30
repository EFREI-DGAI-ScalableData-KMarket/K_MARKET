
package com.kmarket.ordersservice.client;

import com.kmarket.ordersservice.catalog.CatalogProduct;
import com.kmarket.ordersservice.catalog.ProductCatalog;

import io.github.resilience4j.bulkhead.Bulkhead;
import io.github.resilience4j.circuitbreaker.CircuitBreaker;
import io.github.resilience4j.circuitbreaker.CircuitBreakerConfig;
import io.github.resilience4j.retry.Retry;
import io.github.resilience4j.retry.RetryConfig;

import org.junit.jupiter.api.Test;

import java.time.Duration;
import java.util.Collection;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.*;

class ResilientProductCatalogTest {

    private CircuitBreaker newBreaker() {
        return CircuitBreaker.of(
                "catalog-test",
                CircuitBreakerConfig.custom()
                        .slidingWindowSize(10)
                        .minimumNumberOfCalls(10)
                        .failureRateThreshold(50)
                        .build()
        );
    }

    private Retry newRetry(int maxAttempts) {
        return Retry.of(
                "catalog-test",
                RetryConfig.custom()
                        .maxAttempts(maxAttempts)
                        .waitDuration(Duration.ofMillis(1))
                        .retryOnException(
                                ResilientProductCatalog::isTransient
                        )
                        .build()
        );
    }

    private Bulkhead newBulkhead() {
        return Bulkhead.ofDefaults("catalog-test");
    }

    @Test
    void retriesTemporaryFailuresThenSucceeds() {

        AtomicInteger attempts = new AtomicInteger();

        // Fake Catalog:
        // First two requests fail, third succeeds.
        ProductCatalog delegate =
                new ProductCatalog() {

                    @Override
                    public Map<Integer, CatalogProduct> fetchByIds(
                            Collection<Integer> ids) {

                        int attempt = attempts.incrementAndGet();

                        if (attempt <= 2) {
                            throw new RuntimeException(
                                    "Temporary Catalog failure"
                            );
                        }

                        return Map.of();
                    }
                };

        var client = new ResilientProductCatalog(
                delegate,
                newBreaker(),
                newRetry(3),
                newBulkhead()
        );

        var result = client.fetchByIds(List.of(7));

        assertTrue(result.isEmpty());

        // Two failed requests + one successful retry.
        assertEquals(3, attempts.get());
    }

    @Test
    void stopsRetryingAfterMaximumAttempts() {

        AtomicInteger attempts = new AtomicInteger();

        // Fake Catalog: always fails.
        ProductCatalog delegate = ids -> {
            attempts.incrementAndGet();
            throw new RuntimeException("Catalog unavailable");
        };

        var client = new ResilientProductCatalog(
                delegate,
                newBreaker(),
                newRetry(3),
                newBulkhead()
        );

        assertThrows(
                RuntimeException.class,
                () -> client.fetchByIds(List.of(7))
        );

        // Stops after 3 total attempts.
        assertEquals(3, attempts.get());
    }

    @Test
    void breakerOpenPreventsCatalogRequest() {

        AtomicInteger attempts = new AtomicInteger();

        ProductCatalog delegate = ids -> {
            attempts.incrementAndGet();
            return Map.of();
        };

        CircuitBreaker breaker = newBreaker();

        // Force OPEN to test fail-fast behavior.
        breaker.transitionToOpenState();

        var client = new ResilientProductCatalog(
                delegate,
                breaker,
                newRetry(1),
                newBulkhead()
        );

        assertThrows(
                RuntimeException.class,
                () -> client.fetchByIds(List.of(7))
        );

        // No request reached the fake Catalog.
        assertEquals(0, attempts.get());
    }
}
