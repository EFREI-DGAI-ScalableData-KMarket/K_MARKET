package com.kmarket.paymentservice.exception;

import lombok.Getter;

@Getter
public class PaymentDeclinedException extends RuntimeException {
    private final int amountCents;
    private final int limitCents;

    public PaymentDeclinedException(String message, int amountCents, int limitCents) {
        super(message);
        this.amountCents = amountCents;
        this.limitCents = limitCents;
    }
}
