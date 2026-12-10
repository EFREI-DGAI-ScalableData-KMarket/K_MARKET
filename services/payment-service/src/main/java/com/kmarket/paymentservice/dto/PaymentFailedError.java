package com.kmarket.paymentservice.dto;

import com.fasterxml.jackson.annotation.JsonProperty;

import java.util.UUID;

public record PaymentFailedError(
        String code,
        String message,
        @JsonProperty("request_id") String requestId,
        String reason,
        @JsonProperty("amount_cents") Integer amountCents,
        @JsonProperty("limit_cents") Integer limitCents) {
    public static PaymentFailedError amountExceedsLimit(int amountCents, int limitCents) {
        return new PaymentFailedError(
                "PAYMENT_FAILED",
                "Payment declined: amount exceeds the " + limitCents + " cents limit",
                UUID.randomUUID().toString(),
                "amount_exceeds_limit",
                amountCents,
                limitCents);
    }
}
