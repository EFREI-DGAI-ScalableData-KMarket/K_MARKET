package com.kmarket.ordersservice.client;

import com.kmarket.ordersservice.exception.ApiException;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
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
        } catch (ApiException ex) {
            // Sans jeton, rien n'a été débité ; UNCERTAIN pour que la commande soit réconciliée.
            log.warn("Encaissement de la commande {} annulé : pas de jeton de service", orderId, ex);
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
                    .exchange((request, response) -> switch (response.getStatusCode().value()) {
                        case 201 -> PaymentOutcome.SUCCEEDED;
                        case 422 -> PaymentOutcome.DECLINED;
                        case 409 -> {
                            // Clé déjà utilisée (relance après une réponse perdue) : on relit le paiement au lieu de débiter à nouveau.
                            log.info("Encaissement de la commande {} : 409 (déjà fait), relecture du paiement", orderId);
                            PaymentOutcome recovered = lookup(orderId);
                            yield recovered == PaymentOutcome.NOT_FOUND ? PaymentOutcome.UNCERTAIN : recovered;
                        }
                        default -> {
                            log.warn("Encaissement de la commande {} : statut inattendu {}", orderId, response.getStatusCode());
                            yield PaymentOutcome.UNCERTAIN;
                        }
                    });
        } catch (Exception ex) {
            // Timeout ou erreur réseau : le paiement a peut-être eu lieu, ce n'est pas un refus.
            log.warn("Échec de l'encaissement de la commande {} (traité comme UNCERTAIN)", orderId, ex);
            return PaymentOutcome.UNCERTAIN;
        }
    }

    @Override
    public PaymentOutcome lookup(int orderId) {
        String token;
        try {
            token = tokenProvider.getToken();
        } catch (ApiException ex) {
            log.warn("Lecture du paiement de la commande {} annulée : pas de jeton de service", orderId, ex);
            return PaymentOutcome.UNCERTAIN;
        }

        try {
            return restClient.get()
                    .uri("/payments/{orderId}", orderId)
                    .header("Authorization", "Bearer " + token)
                    .exchange((request, response) -> switch (response.getStatusCode().value()) {
                        case 200 -> classify(readStatus(response.bodyTo(Map.class)), orderId);
                        case 404 -> PaymentOutcome.NOT_FOUND;
                        default -> {
                            log.warn("Lecture du paiement de la commande {} : statut inattendu {}", orderId, response.getStatusCode());
                            yield PaymentOutcome.UNCERTAIN;
                        }
                    });
        } catch (Exception ex) {
            log.warn("Échec de la lecture du paiement de la commande {} (traité comme UNCERTAIN)", orderId, ex);
            return PaymentOutcome.UNCERTAIN;
        }
    }

    @Override
    public boolean refund(int orderId) {
        String token;
        try {
            token = tokenProvider.getToken();
        } catch (ApiException ex) {
            log.warn("Remboursement de la commande {} annulé : pas de jeton de service", orderId, ex);
            return false;
        }

        try {
            return restClient.post()
                    .uri("/payments/{orderId}/refund", orderId)
                    .header("Authorization", "Bearer " + token)
                    .exchange((request, response) -> {
                        int code = response.getStatusCode().value();
                        // 409 / 404 : déjà remboursé ou jamais payé, plus rien à compenser.
                        if (response.getStatusCode().is2xxSuccessful() || code == 409 || code == 404) {
                            return true;
                        }
                        log.warn("Remboursement de la commande {} : statut inattendu {}", orderId, response.getStatusCode());
                        return false;
                    });
        } catch (Exception ex) {
            log.warn("Échec du remboursement de la commande {} (issue inconnue, à réconcilier)", orderId, ex);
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
        log.warn("Paiement de la commande {} encore en cours : '{}'", orderId, paymentStatus);
        return PaymentOutcome.UNCERTAIN;
    }
}
