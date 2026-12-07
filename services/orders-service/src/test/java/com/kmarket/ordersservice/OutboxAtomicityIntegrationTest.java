package com.kmarket.ordersservice;

import com.kmarket.ordersservice.dto.OrderCreateRequest;
import com.kmarket.ordersservice.entity.Customer;
import com.kmarket.ordersservice.entity.OutboxEvent;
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
import org.springframework.test.context.TestPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;

import java.util.List;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.doThrow;

@SpringBootTest
@Import({TestcontainersConfiguration.class, TestCatalogConfiguration.class})
@TestPropertySource(properties = "orders.outbox.relay.enabled=false")
class OutboxAtomicityIntegrationTest {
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

    @MockitoSpyBean
    private OutboxEventRepository outboxEventRepository;

    private Integer customerId;

    private static final java.util.concurrent.atomic.AtomicInteger NEXT_CUSTOMER_ID =
            new java.util.concurrent.atomic.AtomicInteger(3_000);

    @BeforeEach
    void setUp() {
        idempotencyKeyRepository.deleteAll();
        orderItemRepository.deleteAll();
        orderRepository.deleteAll();
        outboxEventRepository.deleteAll();
        customerRepository.deleteAll();

        Customer customer = new Customer();
        customer.setId(NEXT_CUSTOMER_ID.getAndIncrement());
        customer.setName("Bob");
        customer.setEmail("bob+" + UUID.randomUUID() + "@market.test");
        customerId = customerRepository.save(customer).getId();
    }

    @Test
    void createOrder_whenOutboxStagingFails_rollsBackEverything() {
        doThrow(new RuntimeException("boom: simulated outbox failure"))
                .when(outboxEventRepository).save(any(OutboxEvent.class));

        String key = UUID.randomUUID().toString();
        var request = new OrderCreateRequest(customerId,
                List.of(new OrderCreateRequest.Item(101, 2)));

        assertThatThrownBy(() -> orderService.createOrder(key, request))
                .isInstanceOf(RuntimeException.class);

        assertThat(orderRepository.count()).isZero();
        assertThat(orderItemRepository.count()).isZero();
        assertThat(idempotencyKeyRepository.count()).isZero();
        assertThat(outboxEventRepository.count()).isZero();
    }
}
