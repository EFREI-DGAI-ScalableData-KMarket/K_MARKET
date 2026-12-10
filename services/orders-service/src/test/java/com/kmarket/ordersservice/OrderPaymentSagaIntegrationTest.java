package com.kmarket.ordersservice;

import com.kmarket.ordersservice.client.PaymentClient;
import com.kmarket.ordersservice.client.PaymentOutcome;
import com.kmarket.ordersservice.client.StockOperationOutcome;
import com.kmarket.ordersservice.client.StockReservationOutcome;
import com.kmarket.ordersservice.dto.OrderCreateRequest;
import com.kmarket.ordersservice.dto.OrderResponse;
import com.kmarket.ordersservice.entity.Customer;
import com.kmarket.ordersservice.exception.ApiException;
import com.kmarket.ordersservice.repository.CustomerRepository;
import com.kmarket.ordersservice.repository.IdempotencyKeyRepository;
import com.kmarket.ordersservice.repository.OrderItemRepository;
import com.kmarket.ordersservice.repository.OrderRepository;
import com.kmarket.ordersservice.repository.OutboxEventRepository;
import com.kmarket.ordersservice.service.OrderService;
import com.kmarket.ordersservice.service.SagaReconciler;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.http.HttpStatus;
import org.springframework.test.context.TestPropertySource;

import java.time.Duration;
import java.util.List;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

@SpringBootTest
@Import({TestcontainersConfiguration.class, TestCatalogConfiguration.class,
        TestStockConfiguration.class, TestPaymentConfiguration.class})
@TestPropertySource(properties = "orders.outbox.relay.enabled=false")
class OrderPaymentSagaIntegrationTest {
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
    @Autowired
    private SagaReconciler reconciler;

    private Integer customerId;

    private static final java.util.concurrent.atomic.AtomicInteger NEXT_CUSTOMER_ID =
            new java.util.concurrent.atomic.AtomicInteger(2_000);

    @BeforeEach
    void setUp() {
        outboxEventRepository.deleteAll();
        idempotencyKeyRepository.deleteAll();
        orderItemRepository.deleteAll();
        orderRepository.deleteAll();
        customerRepository.deleteAll();

        stockClient.outcome.set(StockReservationOutcome.RESERVED);
        stockClient.commitOutcome.set(StockOperationOutcome.DONE);
        stockClient.releaseOutcome.set(StockOperationOutcome.DONE);
        stockClient.commitCalls.set(0);
        stockClient.releaseCalls.set(0);

        paymentClient.captureOutcome.set(PaymentOutcome.SUCCEEDED);
        paymentClient.lookupOutcome.set(PaymentOutcome.UNCERTAIN);
        paymentClient.refundResult.set(Boolean.TRUE);
        paymentClient.captureCalls.set(0);
        paymentClient.lookupCalls.set(0);
        paymentClient.refundCalls.set(0);
        paymentClient.lastKey.set(null);

        Customer customer = new Customer();
        customer.setId(NEXT_CUSTOMER_ID.getAndIncrement());
        customer.setName("Alice");
        customer.setEmail("alice+" + UUID.randomUUID() + "@market.test");
        customerId = customerRepository.save(customer).getId();
    }

    private OrderCreateRequest oneItem() {
        return new OrderCreateRequest(customerId, List.of(new OrderCreateRequest.Item(101, 1)));
    }

    @Test
    void paymentSucceeds_orderBecomesPaid_andStockCommitted() {
        OrderResponse created = orderService.createOrder(UUID.randomUUID().toString(), oneItem());

        assertThat(created.status()).isEqualTo("paid");
        assertThat(paymentClient.captureCalls.get()).isEqualTo(1);
        assertThat(stockClient.commitCalls.get()).isEqualTo(1);
        assertThat(stockClient.releaseCalls.get()).isZero();
        assertThat(outboxEventRepository.count()).isEqualTo(3);
        assertThat(outboxEventRepository.findAll().stream()
                .filter(e -> e.getPayload().contains("\"paid\"")).count()).isEqualTo(1);

        assertThat(paymentClient.lastKey.get()).isEqualTo(PaymentClient.paymentKey(created.id()));
    }

    @Test
    void paymentDeclined_releasesStock_andMarksPaymentFailed() {
        paymentClient.captureOutcome.set(PaymentOutcome.DECLINED);
        String key = UUID.randomUUID().toString();

        assertThatThrownBy(() -> orderService.createOrder(key, oneItem()))
                .isInstanceOf(ApiException.class)
                .satisfies(ex -> assertThat(((ApiException) ex).getStatus())
                        .isEqualTo(HttpStatus.UNPROCESSABLE_CONTENT));

        var order = orderRepository.findAll().get(0);
        assertThat(order.getStatus()).isEqualTo("payment_failed");
        assertThat(stockClient.releaseCalls.get()).isEqualTo(1);
        assertThat(stockClient.commitCalls.get()).isZero();
        assertThat(outboxEventRepository.count()).isEqualTo(3);
        assertThat(outboxEventRepository.findAll().stream()
                .filter(e -> e.getPayload().contains("payment_failed")).count()).isEqualTo(1);
    }

    @Test
    void paymentUncertain_leavesOrderStockReserved_forReconciliation() {
        paymentClient.captureOutcome.set(PaymentOutcome.UNCERTAIN);
        String key = UUID.randomUUID().toString();

        assertThatThrownBy(() -> orderService.createOrder(key, oneItem()))
                .isInstanceOf(ApiException.class)
                .satisfies(ex -> assertThat(((ApiException) ex).getStatus())
                        .isEqualTo(HttpStatus.BAD_GATEWAY));

        var order = orderRepository.findAll().get(0);
        assertThat(order.getStatus()).isEqualTo("stock_reserved");
        assertThat(stockClient.commitCalls.get()).isZero();
        assertThat(stockClient.releaseCalls.get()).isZero();
        assertThat(outboxEventRepository.count()).isEqualTo(2);
    }

    @Test
    void replayAfterUncertainCapture_recoversSuccess_viaLookup_withoutDoubleCharge() {
        String key = UUID.randomUUID().toString();

        paymentClient.captureOutcome.set(PaymentOutcome.UNCERTAIN);
        assertThatThrownBy(() -> orderService.createOrder(key, oneItem()))
                .isInstanceOf(ApiException.class);
        int orderId = orderRepository.findAll().get(0).getId();
        int capturesAfterFirst = paymentClient.captureCalls.get();

        paymentClient.captureOutcome.set(PaymentOutcome.SUCCEEDED);
        OrderResponse resumed = orderService.createOrder(key, oneItem());

        assertThat(resumed.id()).isEqualTo(orderId);
        assertThat(resumed.status()).isEqualTo("paid");
        assertThat(paymentClient.lastKey.get()).isEqualTo(PaymentClient.paymentKey(orderId));
        assertThat(orderRepository.count()).isEqualTo(1);
        assertThat(paymentClient.captureCalls.get()).isGreaterThan(capturesAfterFirst);
    }

    @Test
    void replayAfterUncertainCapture_whenStillUnknown_remainsRecoverable() {
        String key = UUID.randomUUID().toString();
        paymentClient.captureOutcome.set(PaymentOutcome.UNCERTAIN);

        assertThatThrownBy(() -> orderService.createOrder(key, oneItem()))
                .isInstanceOf(ApiException.class);
        assertThatThrownBy(() -> orderService.createOrder(key, oneItem()))
                .isInstanceOf(ApiException.class)
                .satisfies(ex -> assertThat(((ApiException) ex).getStatus())
                        .isEqualTo(HttpStatus.BAD_GATEWAY));

        assertThat(orderRepository.findAll().get(0).getStatus()).isEqualTo("stock_reserved");
        assertThat(stockClient.releaseCalls.get()).isZero();
    }

    @Test
    void paymentDeclined_butStockReleaseUncertain_doesNotCompleteCompensation() {
        paymentClient.captureOutcome.set(PaymentOutcome.DECLINED);
        stockClient.releaseOutcome.set(StockOperationOutcome.UNCERTAIN);
        String key = UUID.randomUUID().toString();

        assertThatThrownBy(() -> orderService.createOrder(key, oneItem()))
                .isInstanceOf(ApiException.class)
                .satisfies(ex -> assertThat(((ApiException) ex).getStatus())
                        .isEqualTo(HttpStatus.BAD_GATEWAY));

        var order = orderRepository.findAll().get(0);
        assertThat(order.getStatus()).isEqualTo("stock_reserved");
        assertThat(order.getStatus()).isNotEqualTo("payment_failed");
        assertThat(outboxEventRepository.count()).isEqualTo(2);
    }

    @Test
    void paymentSucceeds_butStockCommitNotFound_refundsAndFails() {
        paymentClient.captureOutcome.set(PaymentOutcome.SUCCEEDED);
        stockClient.commitOutcome.set(StockOperationOutcome.NOT_FOUND);
        String key = UUID.randomUUID().toString();

        assertThatThrownBy(() -> orderService.createOrder(key, oneItem()))
                .isInstanceOf(ApiException.class)
                .satisfies(ex -> assertThat(((ApiException) ex).getStatus())
                        .isEqualTo(HttpStatus.CONFLICT));

        var order = orderRepository.findAll().get(0);
        assertThat(order.getStatus()).isEqualTo("payment_failed");
        assertThat(paymentClient.refundCalls.get()).isEqualTo(1);
    }

    @Test
    void paymentSucceeds_butStockCommitUncertain_staysStockReservedForRetry() {
        paymentClient.captureOutcome.set(PaymentOutcome.SUCCEEDED);
        stockClient.commitOutcome.set(StockOperationOutcome.UNCERTAIN);
        String key = UUID.randomUUID().toString();

        assertThatThrownBy(() -> orderService.createOrder(key, oneItem()))
                .isInstanceOf(ApiException.class)
                .satisfies(ex -> assertThat(((ApiException) ex).getStatus())
                        .isEqualTo(HttpStatus.BAD_GATEWAY));

        var order = orderRepository.findAll().get(0);
        assertThat(order.getStatus()).isEqualTo("stock_reserved");
        assertThat(paymentClient.refundCalls.get()).isZero();
    }

    @Test
    void replayOfPendingOrder_afterUncertainReservation_recoversViaIdempotentReserve() {
        stockClient.outcome.set(StockReservationOutcome.UNCERTAIN);
        String key = UUID.randomUUID().toString();

        assertThatThrownBy(() -> orderService.createOrder(key, oneItem()))
                .isInstanceOf(ApiException.class)
                .satisfies(ex -> assertThat(((ApiException) ex).getStatus())
                        .isEqualTo(HttpStatus.BAD_GATEWAY));
        int orderId = orderRepository.findAll().get(0).getId();
        assertThat(orderRepository.findById(orderId).orElseThrow().getStatus()).isEqualTo("pending");

        stockClient.outcome.set(StockReservationOutcome.RESERVED);
        OrderResponse resumed = orderService.createOrder(key, oneItem());

        assertThat(resumed.id()).isEqualTo(orderId);
        assertThat(resumed.status()).isEqualTo("paid");
        assertThat(orderRepository.count()).isEqualTo(1);
    }

    @Test
    void replayOfPendingOrder_whenReservationStillUncertain_staysPending() {
        stockClient.outcome.set(StockReservationOutcome.UNCERTAIN);
        String key = UUID.randomUUID().toString();

        assertThatThrownBy(() -> orderService.createOrder(key, oneItem()))
                .isInstanceOf(ApiException.class);
        assertThatThrownBy(() -> orderService.createOrder(key, oneItem()))
                .isInstanceOf(ApiException.class)
                .satisfies(ex -> assertThat(((ApiException) ex).getStatus())
                        .isEqualTo(HttpStatus.BAD_GATEWAY));

        assertThat(orderRepository.findAll().get(0).getStatus()).isEqualTo("pending");
        assertThat(paymentClient.captureCalls.get()).isZero();
    }

    @Test
    void insufficientStock_neverCallsPayment() {
        stockClient.outcome.set(StockReservationOutcome.INSUFFICIENT);
        String key = UUID.randomUUID().toString();

        assertThatThrownBy(() -> orderService.createOrder(key, oneItem()))
                .isInstanceOf(ApiException.class)
                .satisfies(ex -> assertThat(((ApiException) ex).getStatus())
                        .isEqualTo(HttpStatus.UNPROCESSABLE_CONTENT));

        assertThat(orderRepository.findAll().get(0).getStatus()).isEqualTo("rejected");
        assertThat(paymentClient.captureCalls.get()).isZero();
    }

    @Test
    void replayOfPaidOrder_doesNotProcessPaymentAgain() {
        String key = UUID.randomUUID().toString();

        OrderResponse first = orderService.createOrder(key, oneItem());
        assertThat(first.status()).isEqualTo("paid");
        int capturesAfterFirst = paymentClient.captureCalls.get();

        OrderResponse replay = orderService.createOrder(key, oneItem());

        assertThat(replay.id()).isEqualTo(first.id());
        assertThat(replay.status()).isEqualTo("paid");
        assertThat(paymentClient.captureCalls.get()).isEqualTo(capturesAfterFirst);
        assertThat(orderRepository.count()).isEqualTo(1);
        assertThat(outboxEventRepository.count()).isEqualTo(3);
    }

    private int stuckAfterUncertainPayment() {
        paymentClient.captureOutcome.set(PaymentOutcome.UNCERTAIN);
        assertThatThrownBy(() -> orderService.createOrder(UUID.randomUUID().toString(), oneItem()))
                .isInstanceOf(ApiException.class);
        int orderId = orderRepository.findAll().get(0).getId();
        assertThat(orderRepository.findById(orderId).orElseThrow().getStatus()).isEqualTo("stock_reserved");
        paymentClient.captureCalls.set(0);
        return orderId;
    }

    @Test
    void reconciler_finishesOrder_whenPaymentHadActuallySucceeded_withoutNewCharge() {
        int orderId = stuckAfterUncertainPayment();
        paymentClient.lookupOutcome.set(PaymentOutcome.SUCCEEDED);

        assertThat(reconciler.reconcileOlderThan(Duration.ofHours(1))).isZero();

        assertThat(reconciler.reconcileOlderThan(Duration.ZERO)).isEqualTo(1);
        assertThat(orderRepository.findById(orderId).orElseThrow().getStatus()).isEqualTo("paid");
        assertThat(paymentClient.captureCalls.get()).isZero();
        assertThat(stockClient.commitCalls.get()).isEqualTo(1);
        assertThat(reconciler.reconcileOlderThan(Duration.ZERO)).isZero();
    }

    @Test
    void reconciler_neverCharges_whenNoPaymentWasRecorded() {
        int orderId = stuckAfterUncertainPayment();
        paymentClient.lookupOutcome.set(PaymentOutcome.NOT_FOUND);

        assertThat(reconciler.reconcileOlderThan(Duration.ZERO)).isEqualTo(1);
        assertThat(orderRepository.findById(orderId).orElseThrow().getStatus()).isEqualTo("cancelled");
        assertThat(paymentClient.captureCalls.get()).isZero();
        assertThat(stockClient.releaseCalls.get()).isEqualTo(1);
    }

    @Test
    void reconciler_releasesStock_whenPaymentHadBeenDeclined() {
        int orderId = stuckAfterUncertainPayment();
        paymentClient.lookupOutcome.set(PaymentOutcome.DECLINED);

        assertThat(reconciler.reconcileOlderThan(Duration.ZERO)).isEqualTo(1);
        assertThat(orderRepository.findById(orderId).orElseThrow().getStatus()).isEqualTo("payment_failed");
        assertThat(stockClient.releaseCalls.get()).isEqualTo(1);
    }

    @Test
    void reconciler_waits_whilePaymentOutcomeIsStillUnknown() {
        int orderId = stuckAfterUncertainPayment();
        paymentClient.lookupOutcome.set(PaymentOutcome.UNCERTAIN);

        reconciler.reconcileOlderThan(Duration.ZERO);
        assertThat(orderRepository.findById(orderId).orElseThrow().getStatus()).isEqualTo("stock_reserved");
        assertThat(stockClient.releaseCalls.get()).isZero();
    }

    @Test
    void reconciler_cancelsPendingOrder_afterUncertainReservation() {
        stockClient.outcome.set(StockReservationOutcome.UNCERTAIN);
        assertThatThrownBy(() -> orderService.createOrder(UUID.randomUUID().toString(), oneItem()))
                .isInstanceOf(ApiException.class);
        int orderId = orderRepository.findAll().get(0).getId();
        assertThat(orderRepository.findById(orderId).orElseThrow().getStatus()).isEqualTo("pending");

        assertThat(reconciler.reconcileOlderThan(Duration.ZERO)).isEqualTo(1);
        assertThat(orderRepository.findById(orderId).orElseThrow().getStatus()).isEqualTo("cancelled");
        assertThat(stockClient.releaseCalls.get()).isEqualTo(1);
        assertThat(paymentClient.captureCalls.get()).isZero();
    }
}
