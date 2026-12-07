package com.kmarket.ordersservice.client;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.web.client.RestClient;

import java.util.Map;

public class PaymentRestClient implements PaymentClient {
    private static final Logger log = LoggerFactory.getLogger(PaymentRestClient.class);

    private static final String CURRENCY_EUR = "EUR";
    private static final String STATUS_SUCCEEDED = "succeeded";
    private static final String STATUS_REFUNDED = "refunded";
    private static final String STATUS_FAILED = "failed";

    private final RestClient restClient;
    private final ServiceTokenProvider tokenProvider;

    public PaymentRestClient(RestClient.Builder builder, String baseUrl, ServiceTokenProvider tokenProvider) {
        this.restClient = builder.baseUrl(baseUrl).build();
        this.tokenProvider = tokenProvider;
    }

    @Override
    public PaymentOutcome capture(int orderId, long amountCents, String idempotencyKey) {
        String token;
        try {
            token = tokenProvider.getToken();
        // Sans jeton, rien n'a été débité ; UNCERTAIN pour que la commande soit réconciliée.
        } catch (RuntimeException ex) {
            log.warn("Payment capture for order {} aborted: no service token", orderId, ex);
            return PaymentOutcome.UNCERTAIN;
        }

        Map<String, Object> body = Map.of(
                "order_id", orderId,
                "amount_cents", (int) amountCents,
                "currency", CURRENCY_EUR);

        try {
            return restClient.post()
                    .uri("/payments")
                    .contentType(MediaType.APPLICATION_JSON)
                    .header("Authorization", "Bearer " + token)
                    .header("Idempotency-Key", idempotencyKey)
                    .body(body)
                    .exchange((request, response) -> {
                        HttpStatus status = HttpStatus.resolve(response.getStatusCode().value());
                        if (status == HttpStatus.CREATED) {
                            return PaymentOutcome.SUCCEEDED;
                        }
                        if (status == HttpStatus.CONFLICT) {
                            // Clé déjà utilisée (relance après une réponse perdue) : on relit le paiement au lieu de débiter à nouveau.
                            log.info("Payment capture for order {} got 409 (already exists); recovering via lookup",
                                    orderId);
                            PaymentOutcome recovered = lookup(orderId);
                            return recovered == PaymentOutcome.NOT_FOUND ? PaymentOutcome.UNCERTAIN : recovered;
                        }
                        if (status == HttpStatus.UNPROCESSABLE_CONTENT) {
                            return PaymentOutcome.DECLINED;
                        }
                        log.warn("Payment capture for order {} returned unexpected status {}",
                                orderId, response.getStatusCode());
                        return PaymentOutcome.UNCERTAIN;
                    });
        // Timeout ou erreur réseau : le paiement a peut-être eu lieu, ce n'est pas un refus.
        } catch (Exception ex) {
            log.warn("Payment capture for order {} failed (treated as UNCERTAIN)", orderId, ex);
            return PaymentOutcome.UNCERTAIN;
        }
    }

    @Override
    public PaymentOutcome lookup(int orderId) {
        String token;
        try {
            token = tokenProvider.getToken();
        } catch (RuntimeException ex) {
            log.warn("Payment lookup for order {} aborted: no service token", orderId, ex);
            return PaymentOutcome.UNCERTAIN;
        }

        try {
            return restClient.get()
                    .uri("/payments/{orderId}", orderId)
                    .header("Authorization", "Bearer " + token)
                    .exchange((request, response) -> {
                        HttpStatus status = HttpStatus.resolve(response.getStatusCode().value());
                        if (status == HttpStatus.OK) {
                            return classify(readStatus(response.bodyTo(Map.class)), orderId);
                        }
                        if (status == HttpStatus.NOT_FOUND) {
                            return PaymentOutcome.NOT_FOUND;
                        }
                        log.warn("Payment lookup for order {} returned unexpected status {}",
                                orderId, response.getStatusCode());
                        return PaymentOutcome.UNCERTAIN;
                    });
        } catch (Exception ex) {
            log.warn("Payment lookup for order {} failed (treated as UNCERTAIN)", orderId, ex);
            return PaymentOutcome.UNCERTAIN;
        }
    }

    @Override
    public boolean refund(int orderId) {
        String token;
        try {
            token = tokenProvider.getToken();
        } catch (RuntimeException ex) {
            log.warn("Payment refund for order {} aborted: no service token", orderId, ex);
            return false;
        }

        try {
            return restClient.post()
                    .uri("/payments/{orderId}/refund", orderId)
                    .header("Authorization", "Bearer " + token)
                    .exchange((request, response) -> {
                        HttpStatus status = HttpStatus.resolve(response.getStatusCode().value());
                        if (status != null && status.is2xxSuccessful()) {
                            return true;
                        }
                        // Déjà remboursé ou jamais payé : plus rien à compenser.
                        if (status == HttpStatus.CONFLICT || status == HttpStatus.NOT_FOUND) {
                            log.info("Payment refund for order {} returned {} (treated as already compensated)",
                                    orderId, response.getStatusCode());
                            return true;
                        }
                        log.warn("Payment refund for order {} returned unexpected status {}",
                                orderId, response.getStatusCode());
                        return false;
                    });
        } catch (Exception ex) {
            log.warn("Payment refund for order {} failed (uncertain, needs reconciliation)", orderId, ex);
            return false;
        }
    }

    private static String readStatus(Map<?, ?> body) {
        if (body == null) {
            return null;
        }
        Object status = body.get("status");
        return status instanceof String s ? s : null;
    }

    private PaymentOutcome classify(String paymentStatus, int orderId) {
        if (STATUS_SUCCEEDED.equals(paymentStatus) || STATUS_REFUNDED.equals(paymentStatus)) {
            return PaymentOutcome.SUCCEEDED;
        }
        if (STATUS_FAILED.equals(paymentStatus)) {
            return PaymentOutcome.DECLINED;
        }
        log.warn("Payment lookup for order {} returned non-terminal status '{}'", orderId, paymentStatus);
        return PaymentOutcome.UNCERTAIN;
    }
}
