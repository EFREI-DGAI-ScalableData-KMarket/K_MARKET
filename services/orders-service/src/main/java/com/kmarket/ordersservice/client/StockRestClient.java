package com.kmarket.ordersservice.client;

import com.kmarket.ordersservice.exception.ApiException;
import com.kmarket.ordersservice.entity.OrderItem;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.web.client.RestClient;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

public class StockRestClient implements StockClient {
    private static final Logger log = LoggerFactory.getLogger(StockRestClient.class);

    private static final int MAX_BODY_LOG_CHARS = 500;

    private final RestClient restClient;
    private final ServiceTokenProvider tokenProvider;
    private final String baseUrl;

    public StockRestClient(RestClient.Builder builder, String baseUrl, ServiceTokenProvider tokenProvider) {
        this.restClient = builder.baseUrl(baseUrl).build();
        this.baseUrl = baseUrl;
        this.tokenProvider = tokenProvider;
    }

    @Override
    public StockReservationOutcome reserve(int orderId, List<OrderItem> lines) {
        Map<Integer, Integer> qtyByProduct = new LinkedHashMap<>();
        for (OrderItem line : lines) {
            // Une réservation par produit, comme l'attend le contrat Stock.
            qtyByProduct.merge(line.getProductId(), line.getQuantity(), Integer::sum);
        }
        List<Map<String, Object>> items = qtyByProduct.entrySet().stream()
                .map(e -> Map.<String, Object>of("product_id", e.getKey(), "quantity", e.getValue()))
                .toList();

        Map<String, Object> body = Map.of("order_id", orderId, "items", items);

        String token;
        try {
            token = tokenProvider.getToken();
        } catch (ApiException ex) {
            log.warn("Réservation de stock de la commande {} annulée : pas de jeton de service", orderId, ex);
            return StockReservationOutcome.UNCERTAIN;
        }

        try {
            long startNanos = System.nanoTime();
            return restClient.post()
                    .uri("/stock/reserve")
                    .contentType(MediaType.APPLICATION_JSON)
                    .header("Authorization", "Bearer " + token)
                    .body(body)
                    .exchange((request, response) -> {
                        int code = response.getStatusCode().value();
                        HttpStatus status = HttpStatus.resolve(code);
                        long ms = (System.nanoTime() - startNanos) / 1_000_000;
                        if (status == HttpStatus.CREATED) {
                            log.debug("Réservation commande={} -> RESERVED (HTTP 201, {} ms)", orderId, ms);
                            return StockReservationOutcome.RESERVED;
                        }
                        if (status == HttpStatus.UNPROCESSABLE_CONTENT) {
                            log.info("Réservation commande={} -> INSUFFICIENT (HTTP 422, {} ms) : {}",
                                    orderId, ms, readBody(response));
                            return StockReservationOutcome.INSUFFICIENT;
                        }
                        // Erreur technique, pas un manque de stock : la commande reste pending pour la réconciliation.
                        log.warn("Réservation commande={} -> UNCERTAIN : HTTP {} inattendu ({} ms) POST {}/stock/reserve ; corps={}",
                                orderId, code, ms, baseUrl, readBody(response));
                        return StockReservationOutcome.UNCERTAIN;
                    });
        } catch (Exception ex) {
            log.warn("Réservation commande={} -> UNCERTAIN : {} sur POST {}/stock/reserve : {}",
                    orderId, ex.getClass().getSimpleName(), baseUrl, ex.getMessage(), ex);
            return StockReservationOutcome.UNCERTAIN;
        }
    }

    @Override
    public StockOperationOutcome commit(int orderId) {
        return orderScopedOperation("/stock/commit", orderId, "commit", false);
    }

    @Override
    public StockOperationOutcome release(int orderId) {
        return orderScopedOperation("/stock/release", orderId, "release", false);
    }

    @Override
    public StockOperationOutcome createShipment(int orderId) {
        return orderScopedOperation("/shipments", orderId, "shipment", true);
    }

    private StockOperationOutcome orderScopedOperation(String uri, int orderId, String action,
                                                       boolean conflictIsDone) {
        String token;
        try {
            token = tokenProvider.getToken();
        } catch (ApiException ex) {
            log.warn("Stock {} de la commande {} annulé : pas de jeton de service", action, orderId, ex);
            return StockOperationOutcome.UNCERTAIN;
        }

        Map<String, Object> body = Map.of("order_id", orderId);
        try {
            long startNanos = System.nanoTime();
            return restClient.post()
                    .uri(uri)
                    .contentType(MediaType.APPLICATION_JSON)
                    .header("Authorization", "Bearer " + token)
                    .body(body)
                    .exchange((request, response) -> {
                        int code = response.getStatusCode().value();
                        HttpStatus status = HttpStatus.resolve(code);
                        long ms = (System.nanoTime() - startNanos) / 1_000_000;
                        if (status != null && status.is2xxSuccessful()) {
                            log.debug("Stock {} commande={} -> DONE (HTTP {}, {} ms)", action, orderId, code, ms);
                            return StockOperationOutcome.DONE;
                        }
                        if (conflictIsDone && status == HttpStatus.CONFLICT) {
                            log.info("Stock {} commande={} -> DONE (HTTP 409 : déjà fait, {} ms)", action, orderId, ms);
                            return StockOperationOutcome.DONE;
                        }
                        if (status == HttpStatus.NOT_FOUND) {
                            log.info("Stock {} commande={} -> NOT_FOUND (HTTP 404, {} ms)", action, orderId, ms);
                            return StockOperationOutcome.NOT_FOUND;
                        }
                        log.warn("Stock {} commande={} -> UNCERTAIN : HTTP {} inattendu ({} ms) POST {}{} ; corps={}",
                                action, orderId, code, ms, baseUrl, uri, readBody(response));
                        return StockOperationOutcome.UNCERTAIN;
                    });
        } catch (Exception ex) {
            log.warn("Stock {} commande={} -> UNCERTAIN : {} sur POST {}{} : {}",
                    action, orderId, ex.getClass().getSimpleName(), baseUrl, uri, ex.getMessage(), ex);
            return StockOperationOutcome.UNCERTAIN;
        }
    }

    private static String readBody(org.springframework.http.client.ClientHttpResponse response) {
        try {
            byte[] bytes = response.getBody().readAllBytes();
            if (bytes.length == 0) {
                return "<empty>";
            }
            String text = new String(bytes, java.nio.charset.StandardCharsets.UTF_8)
                    .replaceAll("\\s+", " ").trim();
            return text.length() > MAX_BODY_LOG_CHARS ? text.substring(0, MAX_BODY_LOG_CHARS) + "…" : text;
        } catch (Exception ex) {
            return "<unreadable: " + ex.getClass().getSimpleName() + ">";
        }
    }
}
