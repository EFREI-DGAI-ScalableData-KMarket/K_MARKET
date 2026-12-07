package com.kmarket.paymentservice;

import com.kmarket.paymentservice.dto.PaymentCreateRequest;
import com.kmarket.paymentservice.dto.PaymentResponse;
import com.kmarket.paymentservice.entity.Payment;
import com.kmarket.paymentservice.exception.ApiException;
import com.kmarket.paymentservice.exception.PaymentDeclinedException;
import com.kmarket.paymentservice.repository.PaymentRepository;
import com.kmarket.paymentservice.service.PaymentService;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.http.HttpStatus;

import java.util.UUID;
import java.util.concurrent.atomic.AtomicInteger;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

@SpringBootTest
@Import(TestcontainersConfiguration.class)
class PaymentCaptureIntegrationTest {
    private static final AtomicInteger ORDER_IDS = new AtomicInteger(1_000);

    @Autowired
    private PaymentService paymentService;
    @Autowired
    private PaymentRepository paymentRepository;

    private int orderId;

    @BeforeEach
    void setUp() {
        paymentRepository.deleteAll();
        orderId = ORDER_IDS.incrementAndGet();
    }

    private static PaymentCreateRequest request(int orderId, int amountCents) {
        return new PaymentCreateRequest(orderId, amountCents, "EUR");
    }

    @Test
    void capture_validAmount_persistsSucceededPayment() {
        String key = UUID.randomUUID().toString();

        PaymentResponse result = paymentService.capture(key, request(orderId, 4990));

        assertThat(result.id()).isNotNull();
        assertThat(result.orderId()).isEqualTo(orderId);
        assertThat(result.amountCents()).isEqualTo(4990);
        assertThat(result.currency()).isEqualTo("EUR");
        assertThat(result.status()).isEqualTo("succeeded");
        assertThat(result.failureReason()).isNull();

        Payment stored = paymentRepository.findByIdempotencyKey(key).orElseThrow();
        assertThat(stored.getStatus()).isEqualTo("succeeded");
        assertThat(stored.getFailureReason()).isNull();
        assertThat(stored.getCreatedAt()).isNotNull();
        assertThat(paymentRepository.count()).isEqualTo(1);
    }

    @Test
    void capture_amountOverLimit_declinesAndPersistsFailedRow() {
        String key = UUID.randomUUID().toString();

        assertThatThrownBy(() -> paymentService.capture(key, request(orderId, 20001)))
                .isInstanceOf(PaymentDeclinedException.class)
                .satisfies(ex -> {
                    PaymentDeclinedException declined = (PaymentDeclinedException) ex;
                    assertThat(declined.getAmountCents()).isEqualTo(20001);
                    assertThat(declined.getLimitCents()).isEqualTo(20000);
                });

        Payment stored = paymentRepository.findByIdempotencyKey(key).orElseThrow();
        assertThat(stored.getStatus()).isEqualTo("failed");
        assertThat(stored.getFailureReason()).isEqualTo("amount_over_limit");
    }

    @Test
    void capture_exactlyAtLimit_succeeds() {
        PaymentResponse result = paymentService.capture(UUID.randomUUID().toString(),
                request(orderId, 20000));

        assertThat(result.status()).isEqualTo("succeeded");
    }

    @Test
    void capture_sameKeyIdenticalRequest_replaysWithoutNewRow() {
        String key = UUID.randomUUID().toString();

        PaymentResponse first = paymentService.capture(key, request(orderId, 4990));
        PaymentResponse replay = paymentService.capture(key, request(orderId, 4990));

        assertThat(replay.id()).isEqualTo(first.id());
        assertThat(replay.status()).isEqualTo("succeeded");
        assertThat(paymentRepository.count()).isEqualTo(1);
    }

    @Test
    void capture_sameKeyDifferentRequest_isConflict() {
        String key = UUID.randomUUID().toString();
        paymentService.capture(key, request(orderId, 4990));

        assertThatThrownBy(() -> paymentService.capture(key, request(orderId, 5990)))
                .isInstanceOf(ApiException.class)
                .satisfies(ex -> assertThat(((ApiException) ex).getStatus())
                        .isEqualTo(HttpStatus.CONFLICT));

        assertThatThrownBy(() -> paymentService.capture(key, request(orderId + 1, 4990)))
                .isInstanceOf(ApiException.class)
                .satisfies(ex -> assertThat(((ApiException) ex).getStatus())
                        .isEqualTo(HttpStatus.CONFLICT));

        assertThat(paymentRepository.count()).isEqualTo(1);
    }

    @Test
    void capture_declinedKeyReplayed_replaysDecline() {
        String key = UUID.randomUUID().toString();

        assertThatThrownBy(() -> paymentService.capture(key, request(orderId, 25000)))
                .isInstanceOf(PaymentDeclinedException.class);

        assertThatThrownBy(() -> paymentService.capture(key, request(orderId, 25000)))
                .isInstanceOf(PaymentDeclinedException.class);

        assertThat(paymentRepository.count()).isEqualTo(1);
        assertThat(paymentRepository.findByIdempotencyKey(key).orElseThrow().getStatus())
                .isEqualTo("failed");
    }

    @Test
    void getByOrderId_existingPayment_returnsIt() {
        String key = UUID.randomUUID().toString();
        PaymentResponse created = paymentService.capture(key, request(orderId, 4990));

        PaymentResponse found = paymentService.getByOrderId(orderId);

        assertThat(found.id()).isEqualTo(created.id());
        assertThat(found.orderId()).isEqualTo(orderId);
        assertThat(found.status()).isEqualTo("succeeded");
    }

    @Test
    void getByOrderId_unknownOrder_throwsNotFound() {
        assertThatThrownBy(() -> paymentService.getByOrderId(987_654))
                .isInstanceOf(ApiException.class)
                .satisfies(ex -> assertThat(((ApiException) ex).getStatus())
                        .isEqualTo(HttpStatus.NOT_FOUND));
    }

    @Test
    void capture_afterLostResponse_recoversSameResultWithoutDoubleCharge() {
        String key = UUID.randomUUID().toString();

        PaymentResponse first = paymentService.capture(key, request(orderId, 4990));

        PaymentResponse retried = paymentService.capture(key, request(orderId, 4990));
        assertThat(retried.id()).isEqualTo(first.id());

        PaymentResponse recovered = paymentService.getByOrderId(orderId);
        assertThat(recovered.id()).isEqualTo(first.id());
        assertThat(recovered.status()).isEqualTo("succeeded");

        assertThat(paymentRepository.count()).isEqualTo(1);
    }
}
