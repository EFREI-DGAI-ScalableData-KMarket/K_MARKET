package com.kmarket.paymentservice;

import com.kmarket.paymentservice.dto.PaymentCreateRequest;
import com.kmarket.paymentservice.dto.PaymentResponse;
import com.kmarket.paymentservice.exception.ApiException;
import com.kmarket.paymentservice.repository.PaymentRepository;
import com.kmarket.paymentservice.service.PaymentService;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;

import java.util.List;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import static org.assertj.core.api.Assertions.assertThat;

@SpringBootTest
@Import(TestcontainersConfiguration.class)
class PaymentConcurrencyIntegrationTest {
    private static final int THREADS = 8;

    @Autowired
    private PaymentService paymentService;
    @Autowired
    private PaymentRepository paymentRepository;

    private int orderId;

    @BeforeEach
    void setUp() {
        paymentRepository.deleteAll();
        orderId = 5_000;
    }

    @Test
    void concurrentDuplicateCaptures_createExactlyOnePayment() throws Exception {
        String key = UUID.randomUUID().toString();
        PaymentCreateRequest request = new PaymentCreateRequest(orderId, 4990, "EUR");

        CyclicBarrier startLine = new CyclicBarrier(THREADS);
        ExecutorService pool = Executors.newFixedThreadPool(THREADS);

        AtomicInteger succeeded = new AtomicInteger();
        AtomicInteger conflicts = new AtomicInteger();

        try {
            List<Callable<PaymentResponse>> tasks = java.util.Collections.nCopies(THREADS, (Callable<PaymentResponse>) () -> {
                startLine.await();
                try {
                    PaymentResponse r = paymentService.capture(key, request);
                    succeeded.incrementAndGet();
                    return r;
                } catch (ApiException ex) {
                    assertThat(ex.getStatus().value()).isEqualTo(409);
                    conflicts.incrementAndGet();
                    return null;
                }
            });

            List<Future<PaymentResponse>> futures = pool.invokeAll(tasks);
            for (Future<PaymentResponse> f : futures) {
                f.get(30, TimeUnit.SECONDS);
            }
        } finally {
            pool.shutdownNow();
        }

        assertThat(paymentRepository.count()).isEqualTo(1);
        assertThat(paymentRepository.findByIdempotencyKey(key)).isPresent();
        assertThat(paymentRepository.findFirstByOrderIdOrderByIdDesc(orderId)).isPresent();

        assertThat(succeeded.get() + conflicts.get()).isEqualTo(THREADS);
        assertThat(succeeded.get()).isGreaterThanOrEqualTo(1);
    }
}
