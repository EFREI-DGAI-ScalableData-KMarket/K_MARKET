package com.kmarket.ordersservice.client;

public interface PaymentClient {
    PaymentOutcome capture(int orderId, long amountCents, String idempotencyKey);

    PaymentOutcome lookup(int orderId);

    boolean refund(int orderId);

    static String paymentKey(int orderId) {
        return java.util.UUID.nameUUIDFromBytes(
                ("order-payment-" + orderId).getBytes(java.nio.charset.StandardCharsets.UTF_8)).toString();
    }
}
