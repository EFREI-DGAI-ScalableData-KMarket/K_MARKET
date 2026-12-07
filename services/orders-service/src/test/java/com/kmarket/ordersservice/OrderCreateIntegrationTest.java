package com.kmarket.ordersservice;

import com.kmarket.ordersservice.dto.OrderCreateRequest;
import com.kmarket.ordersservice.dto.OrderDetailResponse;
import com.kmarket.ordersservice.dto.OrderResponse;
import com.kmarket.ordersservice.entity.Customer;
import com.kmarket.ordersservice.entity.OrderItem;
import com.kmarket.ordersservice.event.OrderEvent;
import com.kmarket.ordersservice.exception.ApiException;
import com.kmarket.ordersservice.client.PaymentOutcome;
import com.kmarket.ordersservice.client.StockReservationOutcome;
import com.kmarket.ordersservice.repository.CustomerRepository;
import com.kmarket.ordersservice.repository.IdempotencyKeyRepository;
import com.kmarket.ordersservice.repository.OrderItemRepository;
import com.kmarket.ordersservice.repository.OrderRepository;
import com.kmarket.ordersservice.repository.OutboxEventRepository;
import com.kmarket.ordersservice.service.OrderService;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.http.HttpStatus;
import org.springframework.test.context.TestPropertySource;

import java.util.List;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

@SpringBootTest
@Import({TestcontainersConfiguration.class, TestCatalogConfiguration.class, TestStockConfiguration.class, TestPaymentConfiguration.class})
@TestPropertySource(properties = "orders.outbox.relay.enabled=false")
class OrderCreateIntegrationTest {
    @Autowired
    private OrderService orderService;
    @Autowired
    private OrderRepository orderRepository;
    @Autowired
    private OrderItemRepository orderItemRepository;
    @Autowired
    private IdempotencyKeyRepository idempotencyKeyRepository;
    @Autowired
    private CustomerRepository customerRepository;
    @Autowired
    private OutboxEventRepository outboxEventRepository;
    @Autowired
    private TestStockConfiguration.ControllableStockClient stockClient;
    @Autowired
    private TestPaymentConfiguration.ControllablePaymentClient paymentClient;

    private Integer customerId;

    private static final java.util.concurrent.atomic.AtomicInteger NEXT_CUSTOMER_ID =
            new java.util.concurrent.atomic.AtomicInteger(1_000);

    @BeforeEach
    void setUp() {
        outboxEventRepository.deleteAll();
        idempotencyKeyRepository.deleteAll();
        orderItemRepository.deleteAll();
        orderRepository.deleteAll();
        customerRepository.deleteAll();
        stockClient.outcome.set(StockReservationOutcome.RESERVED);
        paymentClient.captureOutcome.set(PaymentOutcome.SUCCEEDED);

        Customer customer = new Customer();
        customer.setId(NEXT_CUSTOMER_ID.getAndIncrement());
        customer.setName("Alice");
        customer.setEmail("alice+" + UUID.randomUUID() + "@market.test");
        customerId = customerRepository.save(customer).getId();
    }

    @Test
    void createOrder_persistsOrderItemsAndIdempotencyKey_inOneTransaction() {
        String key = UUID.randomUUID().toString();
        var request = new OrderCreateRequest(customerId, List.of(
                new OrderCreateRequest.Item(101, 2),
                new OrderCreateRequest.Item(202, 1)));

        OrderResponse created = orderService.createOrder(key, request);

        assertThat(created.id()).isNotNull();
        assertThat(created.customerId()).isEqualTo(customerId);
        assertThat(created.status()).isEqualTo("paid");
        assertThat(created.totalCents()).isPositive();
        assertThat(created.createdAt()).isNotNull();

        assertThat(orderRepository.count()).isEqualTo(1);
        assertThat(orderItemRepository.count()).isEqualTo(2);
        assertThat(idempotencyKeyRepository.findById(key)).isPresent();

        assertThat(outboxEventRepository.count()).isEqualTo(3);
        var placed = outboxEventRepository.findAll().stream()
                .filter(e -> e.getPayload().contains(OrderEvent.ORDER_PLACED))
                .findFirst()
                .orElseThrow();
        assertThat(placed.getTopic()).isEqualTo("orders.events");
        assertThat(placed.getEventKey()).isEqualTo(String.valueOf(created.id()));
        assertThat(placed.getPublishedAt()).isNull();
        assertThat(placed.getPayload())
                .contains("\"event_type\"")
                .contains(OrderEvent.ORDER_PLACED)
                .contains("\"order_id\"")
                .contains(String.valueOf(created.id()));
    }

    @Test
    void getOrder_returnsFrozenProductName_withoutCallingCatalog() {
        String key = UUID.randomUUID().toString();
        OrderResponse created = orderService.createOrder(key, new OrderCreateRequest(customerId,
                List.of(new OrderCreateRequest.Item(101, 2))));

        OrderItem storedLine = orderItemRepository.findByOrderIdOrderById(created.id()).get(0);
        assertThat(storedLine.getProductName()).isEqualTo("Product #101");

        OrderDetailResponse detail = orderService.getOrder(created.id());
        assertThat(detail.items()).hasSize(1);
        OrderDetailResponse.Item item = detail.items().get(0);
        assertThat(item.productId()).isEqualTo(101);
        assertThat(item.productName()).isEqualTo("Product #101");
        assertThat(item.quantity()).isEqualTo(2);
        assertThat(item.lineTotalCents()).isEqualTo(item.unitPriceCents() * 2);
    }

    @Test
    void createOrder_sameKeyTwice_isIdempotentReplay() {
        String key = UUID.randomUUID().toString();
        var request = new OrderCreateRequest(customerId,
                List.of(new OrderCreateRequest.Item(101, 1)));

        OrderResponse first = orderService.createOrder(key, request);
        OrderResponse second = orderService.createOrder(key, request);

        assertThat(second.id()).isEqualTo(first.id());
        assertThat(orderRepository.count()).isEqualTo(1);
        assertThat(orderItemRepository.count()).isEqualTo(1);
        assertThat(idempotencyKeyRepository.count()).isEqualTo(1);

        assertThat(outboxEventRepository.count()).isEqualTo(3);
    }

    @Test
    void createOrder_sameKeyDifferentRequest_returnsConflict() {
        String key = UUID.randomUUID().toString();
        OrderResponse first = orderService.createOrder(key, new OrderCreateRequest(customerId,
                List.of(new OrderCreateRequest.Item(101, 1))));

        var differentRequest = new OrderCreateRequest(customerId,
                List.of(new OrderCreateRequest.Item(101, 5)));

        assertThatThrownBy(() -> orderService.createOrder(key, differentRequest))
                .isInstanceOf(ApiException.class)
                .satisfies(ex -> assertThat(((ApiException) ex).getStatus())
                        .isEqualTo(HttpStatus.CONFLICT));

        assertThat(orderRepository.count()).isEqualTo(1);
        assertThat(orderRepository.findById(first.id())).isPresent();
        assertThat(outboxEventRepository.count()).isEqualTo(3);
    }

    @Test
    void createOrder_sameKeyRequestReordered_isStillIdempotentReplay() {
        String key = UUID.randomUUID().toString();
        var request = new OrderCreateRequest(customerId, List.of(
                new OrderCreateRequest.Item(101, 2),
                new OrderCreateRequest.Item(202, 1)));
        var reordered = new OrderCreateRequest(customerId, List.of(
                new OrderCreateRequest.Item(202, 1),
                new OrderCreateRequest.Item(101, 2)));

        OrderResponse first = orderService.createOrder(key, request);
        OrderResponse replay = orderService.createOrder(key, reordered);

        assertThat(replay.id()).isEqualTo(first.id());
        assertThat(orderRepository.count()).isEqualTo(1);
        assertThat(outboxEventRepository.count()).isEqualTo(3);
    }

    @Test
    void createOrder_unknownCustomer_isRejectedAndRollsBack() {
        String key = UUID.randomUUID().toString();
        var request = new OrderCreateRequest(999_999,
                List.of(new OrderCreateRequest.Item(101, 1)));

        assertThatThrownBy(() -> orderService.createOrder(key, request))
                .isInstanceOf(ApiException.class);

        assertThat(orderRepository.count()).isZero();
        assertThat(orderItemRepository.count()).isZero();
        assertThat(idempotencyKeyRepository.count()).isZero();
        assertThat(outboxEventRepository.count()).isZero();
    }

    @Test
    void createOrder_insufficientStock_rejectsOrderWithoutPayment() {
        stockClient.outcome.set(StockReservationOutcome.INSUFFICIENT);
        String key = UUID.randomUUID().toString();
        var request = new OrderCreateRequest(customerId,
                List.of(new OrderCreateRequest.Item(101, 3)));

        assertThatThrownBy(() -> orderService.createOrder(key, request))
                .isInstanceOf(ApiException.class)
                .satisfies(ex -> assertThat(((ApiException) ex).getStatus())
                        .isEqualTo(HttpStatus.UNPROCESSABLE_CONTENT));

        assertThat(orderRepository.count()).isEqualTo(1);
        var order = orderRepository.findAll().get(0);
        assertThat(order.getStatus()).isEqualTo("rejected");
        assertThat(order.getStatus()).isNotEqualTo("stock_reserved");
        assertThat(outboxEventRepository.count()).isEqualTo(2);
    }

    @Test
    void createOrder_uncertainReservation_leavesOrderPending() {
        stockClient.outcome.set(StockReservationOutcome.UNCERTAIN);
        String key = UUID.randomUUID().toString();
        var request = new OrderCreateRequest(customerId,
                List.of(new OrderCreateRequest.Item(101, 1)));

        assertThatThrownBy(() -> orderService.createOrder(key, request))
                .isInstanceOf(ApiException.class)
                .satisfies(ex -> assertThat(((ApiException) ex).getStatus())
                        .isEqualTo(HttpStatus.BAD_GATEWAY));

        assertThat(orderRepository.count()).isEqualTo(1);
        assertThat(orderRepository.findAll().get(0).getStatus()).isEqualTo("pending");
        assertThat(outboxEventRepository.count()).isEqualTo(1);
    }
}
