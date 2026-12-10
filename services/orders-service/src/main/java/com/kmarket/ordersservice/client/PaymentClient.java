package com.kmarket.ordersservice.client;

import java.nio.charset.StandardCharsets;
import java.util.UUID;

public interface PaymentClient {
    PaymentOutcome capture(int orderId, long amountCents, String idempotencyKey);

    PaymentOutcome lookup(int orderId);

    boolean refund(int orderId);

    static String paymentKey(int orderId) {
        return UUID.nameUUIDFromBytes(
                ("order-payment-" + orderId).getBytes(StandardCharsets.UTF_8)).toString();
    }
}
