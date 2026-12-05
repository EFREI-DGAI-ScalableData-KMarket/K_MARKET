package com.kmarket.ordersservice.controller;

import com.kmarket.ordersservice.dto.OrderCreateRequest;
import com.kmarket.ordersservice.dto.OrderDetailResponse;
import com.kmarket.ordersservice.dto.OrderListResponse;
import com.kmarket.ordersservice.dto.OrderResponse;
import com.kmarket.ordersservice.dto.OrderStatusUpdateRequest;
import com.kmarket.ordersservice.dto.ProductOrderedResponse;
import com.kmarket.ordersservice.exception.ApiException;
import com.kmarket.ordersservice.security.OrderOwnership;
import com.kmarket.ordersservice.service.OrderService;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import org.springframework.http.HttpStatus;
import com.kmarket.ordersservice.security.AuditLog;
import org.springframework.security.core.Authentication;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

import java.util.UUID;

/** REST endpoints for orders. Requires a valid Bearer JWT (see SecurityConfig). */
@RestController
@RequestMapping("/orders")
@RequiredArgsConstructor
public class OrderController {

    /** Contract default page size. */
    private static final int DEFAULT_LIMIT = 50;

    /** Contract maximum page size. */
    private static final int MAX_LIMIT = 200;

    private final OrderService orderService;
    private final OrderOwnership orderOwnership;

    /**
     * {@code GET /orders} — lists recent orders, optionally filtered by
     * {@code status} and/or {@code customer_id}, with offset/limit pagination.
     *
     * <p>Role rule: {@code admin}/{@code analyst}/{@code logistics}/{@code service_account}
     * list all orders (or one customer's with {@code customer_id}); {@code customer} lists
     * only their own; {@code catalog_manager} is refused with 403 (see SecurityConfig).</p>
     */
    @GetMapping
    public OrderListResponse listOrders(
            Authentication authentication,
            @RequestParam(required = false) String status,
            @RequestParam(name = "customer_id", required = false) Integer customerId,
            @RequestParam(defaultValue = "" + DEFAULT_LIMIT) int limit,
            @RequestParam(defaultValue = "0") int offset) {

        if (limit < 1) {
            throw ApiException.badRequest("limit must be >= 1");
        }
        if (offset < 0) {
            throw ApiException.badRequest("offset must be >= 0");
        }
        int effectiveLimit = Math.min(limit, MAX_LIMIT);
        // Un rôle interne (admin, analyst, logistics, service_account) sans filtre voit toutes
        // les commandes (customerId reste null). Un client est toujours ramené à ses propres
        // commandes ; demander celles d'un autre client renvoie 404 (assertCanRead).
        if (customerId == null && !orderOwnership.isPrivileged(authentication)) {
            customerId = orderOwnership.parseSubjectId(authentication);
        }
        orderOwnership.assertCanRead(authentication, customerId);
        return orderService.listOrders(status, customerId, effectiveLimit, offset);
    }

    /**
     * {@code POST /orders} — creates an order (persistence core of the Saga).
     *
     * <p>The {@code Idempotency-Key} header (a UUID) makes retries safe: replaying the
     * same key returns the order created the first time instead of a duplicate. The
     * order, its lines and the idempotency record are written in one transaction.</p>
     *
     * <p>Ownership: a regular caller may only order for their own account (JWT
     * {@code sub} must equal {@code customer_id}); {@code service_account} / {@code admin}
     * may order for any customer (Saga / tooling). See {@link OrderOwnership}.</p>
     */
    @PostMapping
    @ResponseStatus(HttpStatus.CREATED)
    public OrderResponse createOrder(
            Authentication authentication,
            @RequestHeader("Idempotency-Key") String idempotencyKey,
            @Valid @RequestBody OrderCreateRequest request) {

        String key = idempotencyKey == null ? "" : idempotencyKey.trim();
        if (key.isEmpty()) {
            throw ApiException.badRequest("Idempotency-Key header is required");
        }
        try {
            UUID.fromString(key);
        } catch (IllegalArgumentException ex) {
            throw ApiException.badRequest("Idempotency-Key must be a UUID");
        }

        orderOwnership.assertCanCreateFor(authentication, request.customerId());

        OrderResponse order = orderService.createOrder(key, request);
        if (order != null) AuditLog.record(authentication, "createOrder", "commande#" + order.id(),
                "client#" + order.customerId() + ", total=" + order.totalCents() + ", statut=" + order.status());
        return order;
    }

    /**
     * {@code GET /orders/{order_id}} — reads a single order with its customer and its
     * priced lines ({@code OrderDetail}). Returns {@code 404} if the order is unknown.
     *
     * <p>Ownership (identity model: {@code customer_id == auth user id == JWT sub}): a
     * non-privileged caller may only read their own order; reading another customer's order
     * returns {@code 404} (not {@code 403}) so its existence is not disclosed.
     * {@code admin}/{@code analyst}/{@code logistics}/{@code service_account} may read any order.</p>
     */
    @GetMapping("/{order_id}")
    public OrderDetailResponse getOrder(
            Authentication authentication,
            @PathVariable("order_id") int orderId) {
        OrderDetailResponse order = orderService.getOrder(orderId);
        orderOwnership.assertCanReadOrNotFound(authentication, order.customerId(), orderId);
        return order;
    }

    /**
     * {@code GET /orders/products/{product_id}/ordered} — internal: has this product ever been
     * ordered? catalog-service calls it with its service_account before {@code deleteProduct}
     * (an ordered product is archived, never deleted). Roles: service_account, admin (SecurityConfig).
     */
    @GetMapping("/products/{product_id}/ordered")
    public ProductOrderedResponse isProductOrdered(@PathVariable("product_id") int productId) {
        return new ProductOrderedResponse(productId, orderService.isProductOrdered(productId));
    }

    /**
     * {@code PATCH /orders/{order_id}/status} — updates the order status (internal /
     * logistics use). Rejects unknown statuses with {@code 400}, an unknown order with
     * {@code 404} and a forbidden transition (e.g. {@code delivered -> pending}) with
     * {@code 409}.
     */
    @PatchMapping("/{order_id}/status")
    public OrderResponse updateStatus(
            Authentication authentication,
            @PathVariable("order_id") int orderId,
            @Valid @RequestBody OrderStatusUpdateRequest request) {

        OrderResponse order = orderService.updateStatus(orderId, request.status());
        if (order != null) AuditLog.record(authentication, "updateOrderStatus", "commande#" + orderId, "statut → " + order.status());
        return order;
    }
}
