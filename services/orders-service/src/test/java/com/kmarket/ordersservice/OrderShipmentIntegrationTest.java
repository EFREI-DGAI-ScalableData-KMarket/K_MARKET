package com.kmarket.ordersservice;

import com.kmarket.ordersservice.client.PaymentOutcome;
import com.kmarket.ordersservice.client.StockOperationOutcome;
import com.kmarket.ordersservice.client.StockReservationOutcome;
import com.kmarket.ordersservice.domain.OrderStatus;
import com.kmarket.ordersservice.dto.OrderCreateRequest;
import com.kmarket.ordersservice.entity.Customer;
import com.kmarket.ordersservice.exception.ApiException;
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
import java.util.concurrent.atomic.AtomicInteger;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

/**
 * Order tracking: {@code preparing} creates the shipment in the Stock service, then the order
 * follows its shipment ({@code shipped}, {@code delivered}) from the shipment events. Real
 * (Testcontainers) PostgreSQL; the Kafka listener is off so the events are applied directly.
 */
@SpringBootTest
@Import({TestcontainersConfiguration.class, TestCatalogConfiguration.class,
        TestStockConfiguration.class, TestPaymentConfiguration.class})
@TestPropertySource(properties = {"orders.outbox.relay.enabled=false", "orders.shipment-listener.enabled=false"})
class OrderShipmentIntegrationTest {

    private static final AtomicInteger NEXT_CUSTOMER_ID = new AtomicInteger(3_000);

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

    private int orderId;

    @BeforeEach
    void paidOrder() {
        outboxEventRepository.deleteAll();
        idempotencyKeyRepository.deleteAll();
        orderItemRepository.deleteAll();
        orderRepository.deleteAll();
        customerRepository.deleteAll();

        stockClient.outcome.set(StockReservationOutcome.RESERVED);
        stockClient.commitOutcome.set(StockOperationOutcome.DONE);
        stockClient.shipmentOutcome.set(StockOperationOutcome.DONE);
        stockClient.shipmentCalls.set(0);
        paymentClient.captureOutcome.set(PaymentOutcome.SUCCEEDED);

        Customer customer = new Customer();
        customer.setId(NEXT_CUSTOMER_ID.getAndIncrement());
        customer.setName("Alice");
        customer.setEmail("alice+" + UUID.randomUUID() + "@market.test");
        int customerId = customerRepository.save(customer).getId();

        orderId = orderService.createOrder(UUID.randomUUID().toString(),
                new OrderCreateRequest(customerId, List.of(new OrderCreateRequest.Item(101, 1)))).id();
        assertThat(status()).isEqualTo("paid");
        outboxEventRepository.deleteAll();          // only the events of the test itself are counted
    }

    private String status() {
        return orderRepository.findById(orderId).orElseThrow().getStatus();
    }

    /** Outbox events moving the order to {@code target} (jsonb may add a space after the colon). */
    private long eventsTo(String target) {
        java.util.regex.Pattern toTarget = java.util.regex.Pattern.compile("\"status\":\\s*\"" + target + "\"");
        return outboxEventRepository.findAll().stream()
                .filter(e -> toTarget.matcher(e.getPayload()).find()).count();
    }

    private static HttpStatus statusOf(Throwable ex) {
        return ((ApiException) ex).getStatus();
    }

    @Test
    void preparing_createsTheShipment_thenMovesTheOrder() {
        assertThat(orderService.updateStatus(orderId, "preparing").status()).isEqualTo("preparing");
        assertThat(stockClient.shipmentCalls.get()).isEqualTo(1);
        assertThat(eventsTo("preparing")).isEqualTo(1);

        // Second click: nothing to do, no second shipment call, no duplicate event.
        assertThat(orderService.updateStatus(orderId, "preparing").status()).isEqualTo("preparing");
        assertThat(stockClient.shipmentCalls.get()).isEqualTo(1);
        assertThat(eventsTo("preparing")).isEqualTo(1);
    }

    @Test
    void preparing_withoutReservation_isConflict_andOrderStaysPaid() {
        stockClient.shipmentOutcome.set(StockOperationOutcome.NOT_FOUND);
        assertThatThrownBy(() -> orderService.updateStatus(orderId, "preparing"))
                .isInstanceOf(ApiException.class)
                .satisfies(ex -> assertThat(statusOf(ex)).isEqualTo(HttpStatus.CONFLICT));
        assertThat(status()).isEqualTo("paid");
        assertThat(outboxEventRepository.count()).isZero();
    }

    @Test
    void preparing_whenStockDoesNotAnswer_isServiceUnavailable_andCanBeRetried() {
        stockClient.shipmentOutcome.set(StockOperationOutcome.UNCERTAIN);
        assertThatThrownBy(() -> orderService.updateStatus(orderId, "preparing"))
                .isInstanceOf(ApiException.class)
                .satisfies(ex -> assertThat(statusOf(ex)).isEqualTo(HttpStatus.SERVICE_UNAVAILABLE));
        assertThat(status()).isEqualTo("paid");

        stockClient.shipmentOutcome.set(StockOperationOutcome.DONE);   // Stock is back (409 = DONE too)
        assertThat(orderService.updateStatus(orderId, "preparing").status()).isEqualTo("preparing");
    }

    @Test
    void shippedAndDelivered_cannotBeSetByHand() {
        orderService.updateStatus(orderId, "preparing");
        for (String target : List.of("shipped", "delivered")) {
            assertThatThrownBy(() -> orderService.updateStatus(orderId, target))
                    .isInstanceOf(ApiException.class)
                    .satisfies(ex -> assertThat(statusOf(ex)).isEqualTo(HttpStatus.CONFLICT));
        }
        assertThat(status()).isEqualTo("preparing");
    }

    @Test
    void orderFollowsItsShipment_andReplaysChangeNothing() {
        orderService.updateStatus(orderId, "preparing");

        assertThat(orderService.applyShipmentStatus(orderId, OrderStatus.SHIPPED)).isTrue();
        assertThat(status()).isEqualTo("shipped");
        assertThat(orderService.applyShipmentStatus(orderId, OrderStatus.SHIPPED)).isFalse();   // replay

        assertThat(orderService.applyShipmentStatus(orderId, OrderStatus.DELIVERED)).isTrue();
        assertThat(status()).isEqualTo("delivered");
        assertThat(orderService.applyShipmentStatus(orderId, OrderStatus.SHIPPED)).isFalse();   // late replay

        assertThat(eventsTo("shipped")).isEqualTo(1);
        assertThat(eventsTo("delivered")).isEqualTo(1);
    }

    @Test
    void deliveredWhilePreparing_appliesBothSteps() {
        orderService.updateStatus(orderId, "preparing");
        assertThat(orderService.applyShipmentStatus(orderId, OrderStatus.DELIVERED)).isTrue();
        assertThat(status()).isEqualTo("delivered");
        assertThat(eventsTo("shipped")).isEqualTo(1);
        assertThat(eventsTo("delivered")).isEqualTo(1);
    }

    @Test
    void shipmentEvent_forAPaidOrder_orAnUnknownOrder_isIgnored() {
        assertThat(orderService.applyShipmentStatus(orderId, OrderStatus.SHIPPED)).isFalse();
        assertThat(status()).isEqualTo("paid");
        assertThat(orderService.applyShipmentStatus(999_999_999, OrderStatus.SHIPPED)).isFalse();
    }
}
