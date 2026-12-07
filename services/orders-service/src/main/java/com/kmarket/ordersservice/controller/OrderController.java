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

@RestController
@RequestMapping("/orders")
@RequiredArgsConstructor
public class OrderController {
    private static final int DEFAULT_LIMIT = 50;

    private static final int MAX_LIMIT = 200;

    private final OrderService orderService;
    private final OrderOwnership orderOwnership;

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
        // Un client est toujours ramené à ses propres commandes.
        if (customerId == null && !orderOwnership.isPrivileged(authentication)) {
            customerId = orderOwnership.parseSubjectId(authentication);
        }
        orderOwnership.assertCanRead(authentication, customerId);
        return orderService.listOrders(status, customerId, effectiveLimit, offset);
    }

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

    @GetMapping("/{order_id}")
    public OrderDetailResponse getOrder(
            Authentication authentication,
            @PathVariable("order_id") int orderId) {
        OrderDetailResponse order = orderService.getOrder(orderId);
        // 404 et non 403 : un client ne doit pas savoir qu'une commande d'un autre existe.
        orderOwnership.assertCanReadOrNotFound(authentication, order.customerId(), orderId);
        return order;
    }

    @GetMapping("/products/{product_id}/ordered")
    public ProductOrderedResponse isProductOrdered(@PathVariable("product_id") int productId) {
        return new ProductOrderedResponse(productId, orderService.isProductOrdered(productId));
    }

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
