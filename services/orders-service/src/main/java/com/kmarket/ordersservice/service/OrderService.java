package com.kmarket.ordersservice.service;

import com.kmarket.ordersservice.catalog.CatalogProduct;
import com.kmarket.ordersservice.catalog.ProductCatalog;
import com.kmarket.ordersservice.client.PaymentClient;
import com.kmarket.ordersservice.client.PaymentOutcome;
import com.kmarket.ordersservice.client.StockClient;
import com.kmarket.ordersservice.client.StockOperationOutcome;
import com.kmarket.ordersservice.client.StockReservationOutcome;
import com.kmarket.ordersservice.domain.OrderStatus;
import com.kmarket.ordersservice.dto.OrderCreateRequest;
import com.kmarket.ordersservice.dto.OrderDetailResponse;
import com.kmarket.ordersservice.dto.OrderListResponse;
import com.kmarket.ordersservice.dto.OrderResponse;
import com.kmarket.ordersservice.entity.Customer;
import com.kmarket.ordersservice.entity.IdempotencyKey;
import com.kmarket.ordersservice.entity.Order;
import com.kmarket.ordersservice.entity.OrderItem;
import com.kmarket.ordersservice.event.OrderEvent;
import com.kmarket.ordersservice.event.OrderEventPublisher;
import com.kmarket.ordersservice.exception.ApiException;
import com.kmarket.ordersservice.repository.CustomerRepository;
import com.kmarket.ordersservice.repository.IdempotencyKeyRepository;
import com.kmarket.ordersservice.repository.OrderItemRepository;
import com.kmarket.ordersservice.repository.OrderRepository;
import jakarta.persistence.criteria.Predicate;
import lombok.RequiredArgsConstructor;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.context.annotation.Lazy;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.data.jpa.domain.Specification;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HexFormat;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.springframework.beans.factory.annotation.Autowired;

@Service
@RequiredArgsConstructor
public class OrderService {
    private static final Logger log = LoggerFactory.getLogger(OrderService.class);

    private final OrderRepository orderRepository;
    private final OrderItemRepository orderItemRepository;
    private final CustomerRepository customerRepository;
    private final IdempotencyKeyRepository idempotencyKeyRepository;
    private final ProductCatalog productCatalog;
    private final StockClient stockClient;
    private final PaymentClient paymentClient;
    private final OrderEventPublisher orderEventPublisher;

    // Passer par le proxy Spring, sinon @Transactional est ignoré sur this.method().
    @Autowired
    @Lazy
    private OrderService self;

    @Transactional(readOnly = true)
    public OrderListResponse listOrders(String status, Integer customerId, int limit, int offset) {
        Specification<Order> spec = buildSpecification(status, customerId);

        int page = offset / limit;
        PageRequest pageable = PageRequest.of(page, limit,
                Sort.by(Sort.Direction.DESC, "createdAt"));

        List<OrderResponse> items = orderRepository.findAll(spec, pageable).stream()
                .map(OrderResponse::from)
                .toList();
        long total = orderRepository.count(spec);

        return new OrderListResponse(items, total);
    }

    @Transactional(readOnly = true)
    public OrderDetailResponse getOrder(int orderId) {
        Order order = orderRepository.findById(orderId)
                .orElseThrow(() -> ApiException.notFound("Order " + orderId + " not found"));

        Customer customer = customerRepository.findById(order.getCustomerId()).orElse(null);
        OrderDetailResponse.Customer customerDto = customer == null ? null
                : new OrderDetailResponse.Customer(customer.getId(), customer.getName(), customer.getEmail());

        List<OrderDetailResponse.Item> items = orderItemRepository.findByOrderIdOrderById(order.getId()).stream()
                .map(line -> {
                    String productName = line.getProductName() != null
                            ? line.getProductName()
                            : "Product #" + line.getProductId();
                    return new OrderDetailResponse.Item(
                            line.getProductId(),
                            productName,
                            line.getQuantity(),
                            line.getUnitPriceCents(),
                            line.getUnitPriceCents() * line.getQuantity());
                })
                .toList();

        return new OrderDetailResponse(
                order.getId(),
                order.getCustomerId(),
                order.getStatus(),
                order.getTotalCents(),
                order.getCreatedAt(),
                order.getUpdatedAt(),
                customerDto,
                items);
    }

    @Transactional(readOnly = true)
    public boolean isProductOrdered(int productId) {
        return orderItemRepository.existsByProductId(productId);
    }

    public OrderResponse updateStatus(int orderId, String rawStatus) {
        OrderStatus target;
        try {
            target = OrderStatus.fromValue(rawStatus);
        } catch (IllegalArgumentException ex) {
            throw ApiException.badRequest(
                    "Unknown status '" + rawStatus + "'. Known values: " + OrderStatus.knownValues());
        }

        if (target == OrderStatus.SHIPPED || target == OrderStatus.DELIVERED) {
            throw ApiException.conflict("Status '" + target.value() + "' follows the shipment: "
                    + "advance the shipment instead (PATCH /shipments/{shipment_id}/status)");
        }

        if (target == OrderStatus.PREPARING) {
            OrderStatus current = self.currentStatus(orderId);
            if (current != OrderStatus.PREPARING) {
                if (!current.canTransitionTo(target)) {
                    throw ApiException.conflict(
                            "Invalid status transition: " + current.value() + " -> " + target.value());
                }
                switch (stockClient.createShipment(orderId)) {
                    case DONE -> { }
                    case NOT_FOUND -> throw ApiException.conflict(
                            "Order " + orderId + " has no stock reservation: its shipment cannot be created");
                    case UNCERTAIN -> throw new ApiException(HttpStatus.SERVICE_UNAVAILABLE, "STOCK_UNAVAILABLE",
                            "Stock service did not confirm the shipment: order " + orderId
                                    + " stays '" + current.value() + "', retry later");
                }
            }
        }

        return self.transition(orderId, target);
    }

    @Transactional(readOnly = true)
    public OrderStatus currentStatus(int orderId) {
        Order order = orderRepository.findById(orderId)
                .orElseThrow(() -> ApiException.notFound("Order " + orderId + " not found"));
        return OrderStatus.fromValue(order.getStatus());
    }

    @Transactional
    public boolean applyShipmentStatus(int orderId, OrderStatus target) {
        if (target != OrderStatus.SHIPPED && target != OrderStatus.DELIVERED) {
            throw new IllegalArgumentException("Not a shipment-driven status: " + target);
        }
        Order order = orderRepository.findById(orderId).orElse(null);
        if (order == null) {
            log.warn("Événement d'expédition ignoré : commande {} inconnue", orderId);
            return false;
        }
        OrderStatus current = OrderStatus.fromValue(order.getStatus());
        if (current == target || current == OrderStatus.DELIVERED) {
            return false;
        }
        List<OrderStatus> steps = current == OrderStatus.PREPARING && target == OrderStatus.DELIVERED
                ? List.of(OrderStatus.SHIPPED, OrderStatus.DELIVERED)
                : List.of(target);
        if (!current.canTransitionTo(steps.get(0))) {
            log.warn("Expédition de la commande {} à '{}' mais commande à '{}' : non appliqué",
                    orderId, target.value(), current.value());
            return false;
        }
        for (OrderStatus next : steps) {
            order.setStatus(next.value());
            orderRepository.saveAndFlush(order);
            orderEventPublisher.publish(OrderEvent.statusChanged(
                    order.getId(), order.getCustomerId(), current.value(), next.value(), order.getTotalCents()));
            current = next;
        }
        return true;
    }

    public OrderResponse createOrder(String idempotencyKey, OrderCreateRequest request) {
        // Rejeu : on reprend la saga là où son statut en base l'a laissée, sans rappeler le catalogue.
        if (idempotencyKeyRepository.findById(idempotencyKey).isPresent()) {
            return resumeSaga(self.replayOrderId(idempotencyKey, requestHash(request)));
        }

        // Aucun appel HTTP pendant une transaction : le prix est demandé avant la Tx1.
        PricedOrder pricedOrderLine = priceLines(request);

        PersistResult persisted = self.persistPendingOrder(idempotencyKey, request, pricedOrderLine);
        if (persisted.replay()) {
            return resumeSaga(persisted.response().id());
        }

        int orderId = persisted.response().id();

        return reserveAndContinue(orderId, persisted.lines(), persisted.response().totalCents());
    }

    private OrderResponse reserveAndContinue(int orderId, List<OrderItem> lines, int totalCents) {
        StockReservationOutcome reservation = stockClient.reserve(orderId, lines);
        switch (reservation) {
            case RESERVED -> self.transition(orderId, OrderStatus.STOCK_RESERVED);
            case INSUFFICIENT -> {
                self.transition(orderId, OrderStatus.REJECTED);
                throw new ApiException(HttpStatus.UNPROCESSABLE_CONTENT,
                        "INSUFFICIENT_STOCK",
                        "Insufficient stock: order " + orderId + " was rejected (no payment attempted)");
            }
            default -> throw ApiException.upstream(
                    "Stock reservation outcome is uncertain for order " + orderId
                            + "; the order stays pending for reconciliation");
        }

        return runPaymentAndFinalize(orderId, totalCents);
    }

    // Constate et conclut, sans jamais encaisser : un débit des jours plus tard ne serait pas consenti.
    public String reconcile(int orderId) {
        String status = orderRepository.findById(orderId).map(Order::getStatus).orElse("missing");
        try {
            if (OrderStatus.PENDING.value().equals(status)) {
                if (stockClient.release(orderId) != StockOperationOutcome.UNCERTAIN) {
                    self.transition(orderId, OrderStatus.CANCELLED);
                }
            } else if (OrderStatus.STOCK_RESERVED.value().equals(status)) {
                switch (paymentClient.lookup(orderId)) {
                    case SUCCEEDED -> finalizePaidOrder(orderId);
                    case DECLINED -> {
                        compensateReleaseStock(orderId);
                        self.transition(orderId, OrderStatus.PAYMENT_FAILED);
                    }
                    case NOT_FOUND -> {
                        compensateReleaseStock(orderId);
                        self.transition(orderId, OrderStatus.CANCELLED);
                    }
                    default -> { } // toujours inconnu : nouvel essai au tour suivant
                }
            }
        } catch (ApiException ex) {
            // compensation incertaine : on relit le statut réellement atteint
        }
        return orderRepository.findById(orderId).map(Order::getStatus).orElse("missing");
    }

    private OrderResponse resumeSaga(int orderId) {
        Order order = orderRepository.findById(orderId)
                .orElseThrow(() -> ApiException.conflict(
                        "Idempotency key already used but its order is missing"));
        String status = order.getStatus();
        if (OrderStatus.PENDING.value().equals(status)) {
            List<OrderItem> lines = orderItemRepository.findByOrderIdOrderById(orderId);
            return reserveAndContinue(orderId, lines, order.getTotalCents());
        }
        if (OrderStatus.STOCK_RESERVED.value().equals(status)) {
            return runPaymentAndFinalize(orderId, order.getTotalCents());
        }
        return OrderResponse.from(order);
    }

    private OrderResponse runPaymentAndFinalize(int orderId, int totalCents) {
        String paymentKey = PaymentClient.paymentKey(orderId);
        PaymentOutcome payment = paymentClient.capture(orderId, totalCents, paymentKey);
        switch (payment) {
            case SUCCEEDED -> {
                return finalizePaidOrder(orderId);
            }
            case DECLINED -> {
                compensateReleaseStock(orderId);
                self.transition(orderId, OrderStatus.PAYMENT_FAILED);
                throw new ApiException(HttpStatus.UNPROCESSABLE_CONTENT,
                        "PAYMENT_FAILED",
                        "Payment was declined for order " + orderId
                                + "; the stock reservation has been released");
            }
            default -> throw ApiException.upstream(
                    "Payment outcome is uncertain for order " + orderId
                            + "; the order stays stock_reserved for reconciliation");
        }
    }

    private OrderResponse finalizePaidOrder(int orderId) {
        StockOperationOutcome commit = stockClient.commit(orderId);
        switch (commit) {
            case DONE -> {
                return self.transition(orderId, OrderStatus.PAID);
            }
            // Payé mais réservation disparue : on rembourse.
            case NOT_FOUND -> {
                paymentClient.refund(orderId);
                self.transition(orderId, OrderStatus.PAYMENT_FAILED);
                throw new ApiException(HttpStatus.CONFLICT,
                        "STOCK_COMMIT_FAILED",
                        "Payment succeeded but the stock reservation for order " + orderId
                                + " is gone; the payment has been refunded");
            }
            default -> throw ApiException.upstream(
                    "Stock commit is uncertain for order " + orderId
                            + "; payment already succeeded, the order stays stock_reserved for reconciliation");
        }
    }

    private void compensateReleaseStock(int orderId) {
        StockOperationOutcome release = stockClient.release(orderId);
        if (release == StockOperationOutcome.UNCERTAIN) {
            throw ApiException.upstream(
                    "Stock release is uncertain for order " + orderId
                            + "; cannot complete payment_failed compensation, leaving it for reconciliation");
        }
    }

    PricedOrder priceLines(OrderCreateRequest request) {
        Set<Integer> productIds = new LinkedHashSet<>();
        request.items().forEach(item -> productIds.add(item.productId()));
        Map<Integer, CatalogProduct> products = productCatalog.fetchByIds(productIds);

        long totalCents = 0;
        List<OrderItem> lines = new ArrayList<>(request.items().size());
        for (OrderCreateRequest.Item item : request.items()) {
            CatalogProduct product = products.get(item.productId());
            if (product == null) {
                throw new ApiException(HttpStatus.UNPROCESSABLE_CONTENT,
                        "UNPROCESSABLE", "Unknown product_id " + item.productId());
            }
            if (!product.active()) {
                throw new ApiException(HttpStatus.UNPROCESSABLE_CONTENT,
                        "UNPROCESSABLE", "Product " + item.productId() + " is no longer available");
            }
            OrderItem line = new OrderItem();
            line.setProductId(item.productId());
            line.setProductName(product.name());
            line.setQuantity(item.quantity());
            line.setUnitPriceCents(product.priceCents());
            lines.add(line);
            totalCents += (long) product.priceCents() * item.quantity();
        }
        if (totalCents > Integer.MAX_VALUE) {
            throw ApiException.badRequest("Order total exceeds the supported maximum");
        }
        return new PricedOrder(lines, (int) totalCents);
    }

    public record PricedOrder(List<OrderItem> lines, int totalCents) {}

    @Transactional(readOnly = true)
    public int replayOrderId(String idempotencyKey, String requestHash) {
        IdempotencyKey key = idempotencyKeyRepository.findById(idempotencyKey)
                .orElseThrow(() -> ApiException.conflict("Idempotency key vanished"));
        if (key.getRequestHash() != null && !key.getRequestHash().equals(requestHash)) {
            throw ApiException.conflict("Idempotency-Key already used with a different request payload");
        }
        return key.getOrderId();
    }

    @Transactional
    public PersistResult persistPendingOrder(String idempotencyKey, OrderCreateRequest request,
                                             PricedOrder priced) {
        String requestHash = requestHash(request);

        var existing = idempotencyKeyRepository.findById(idempotencyKey);
        if (existing.isPresent()) {
            IdempotencyKey key = existing.get();
            if (key.getRequestHash() != null && !key.getRequestHash().equals(requestHash)) {
                throw ApiException.conflict(
                        "Idempotency-Key already used with a different request payload");
            }
            OrderResponse replay = orderRepository.findById(key.getOrderId())
                    .map(OrderResponse::from)
                    .orElseThrow(() -> ApiException.conflict(
                            "Idempotency key already used but its order is missing"));
            return PersistResult.replay(replay);
        }

        if (!customerRepository.existsById(request.customerId())) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_CONTENT,
                    "UNPROCESSABLE", "Unknown customer_id " + request.customerId());
        }

        List<OrderItem> lines = priced.lines();
        long totalCents = priced.totalCents();

        Order order = new Order();
        order.setCustomerId(request.customerId());
        order.setStatus(OrderStatus.PENDING.value());
        order.setTotalCents((int) totalCents);
        orderRepository.saveAndFlush(order);

        for (OrderItem line : lines) {
            line.setOrderId(order.getId());
            line.setOrderCreatedAt(order.getCreatedAt());
        }
        orderItemRepository.saveAll(lines);

        try {
            idempotencyKeyRepository.saveAndFlush(
                    new IdempotencyKey(idempotencyKey, order.getId(), order.getCreatedAt(), requestHash));
        } catch (DataIntegrityViolationException ex) {
            // Deux requêtes simultanées avec la même clé : la seconde perd sur la clé primaire.
            throw ApiException.conflict("Order already created for this Idempotency-Key");
        }

        orderEventPublisher.publish(OrderEvent.placed(
                order.getId(), order.getCustomerId(), order.getStatus(), order.getTotalCents()));

        return PersistResult.created(OrderResponse.from(order), lines);
    }

    @Transactional
    public OrderResponse transition(int orderId, OrderStatus target) {
        Order order = orderRepository.findById(orderId)
                .orElseThrow(() -> ApiException.notFound("Order " + orderId + " not found"));
        OrderStatus current = OrderStatus.fromValue(order.getStatus());
        if (current == target) {
            return OrderResponse.from(order);
        }
        if (!current.canTransitionTo(target)) {
            throw ApiException.conflict(
                    "Invalid status transition: " + current.value() + " -> " + target.value());
        }
        order.setStatus(target.value());
        orderRepository.saveAndFlush(order);
        orderEventPublisher.publish(OrderEvent.statusChanged(
                order.getId(), order.getCustomerId(), current.value(), target.value(), order.getTotalCents()));
        return OrderResponse.from(order);
    }

    public record PersistResult(OrderResponse response, List<OrderItem> lines, boolean replay) {
        static PersistResult created(OrderResponse response, List<OrderItem> lines) {
            return new PersistResult(response, lines, false);
        }

        static PersistResult replay(OrderResponse response) {
            return new PersistResult(response, List.of(), true);
        }
    }

    private String requestHash(OrderCreateRequest request) {
        StringBuilder canonical = new StringBuilder();
        canonical.append("customer=").append(request.customerId()).append(';');
        request.items().stream()
                .sorted(Comparator.comparing(OrderCreateRequest.Item::productId))
                .forEach(item -> canonical.append(item.productId())
                        .append(':').append(item.quantity()).append(','));

        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] hash = digest.digest(canonical.toString().getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(hash);
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 not available", ex);
        }
    }

    private Specification<Order> buildSpecification(String status, Integer customerId) {
        return (root, query, cb) -> {
            List<Predicate> predicates = new ArrayList<>();
            if (status != null) {
                predicates.add(cb.equal(root.get("status"), status));
            }
            if (customerId != null) {
                predicates.add(cb.equal(root.get("customerId"), customerId));
            }
            return cb.and(predicates.toArray(Predicate[]::new));
        };
    }
}
