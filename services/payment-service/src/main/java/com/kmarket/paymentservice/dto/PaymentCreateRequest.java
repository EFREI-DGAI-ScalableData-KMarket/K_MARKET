package com.kmarket.paymentservice.dto;

import com.fasterxml.jackson.annotation.JsonProperty;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;

public record PaymentCreateRequest(
        @NotNull @JsonProperty("order_id") Integer orderId,
        @NotNull @Min(1) @JsonProperty("amount_cents") Integer amountCents,
        @Pattern(regexp = "EUR", message = "currency must be EUR") String currency) {
    public static final String DEFAULT_CURRENCY = "EUR";

    public String effectiveCurrency() {
        return currency == null || currency.isBlank() ? DEFAULT_CURRENCY : currency;
    }
}
