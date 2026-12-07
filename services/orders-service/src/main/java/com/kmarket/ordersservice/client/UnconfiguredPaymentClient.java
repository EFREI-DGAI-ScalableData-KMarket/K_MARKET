package com.kmarket.ordersservice.client;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

public class UnconfiguredPaymentClient implements PaymentClient {
    private static final Logger log = LoggerFactory.getLogger(UnconfiguredPaymentClient.class);

    @Override
    public PaymentOutcome capture(int orderId, long amountCents, String idempotencyKey) {
        log.warn("Payment service is not configured (set PAYMENT_BASE_URL): cannot capture order {}", orderId);
        return PaymentOutcome.UNCERTAIN;
    }

    @Override
    public PaymentOutcome lookup(int orderId) {
        log.warn("Payment service is not configured (set PAYMENT_BASE_URL): cannot look up order {}", orderId);
        return PaymentOutcome.UNCERTAIN;
    }

    @Override
    public boolean refund(int orderId) {
        log.warn("Payment service is not configured (set PAYMENT_BASE_URL): cannot refund order {}", orderId);
        return false;
    }
}
