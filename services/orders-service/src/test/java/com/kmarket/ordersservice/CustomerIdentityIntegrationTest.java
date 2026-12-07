package com.kmarket.ordersservice;

import com.kmarket.ordersservice.dto.OrderCreateRequest;
import com.kmarket.ordersservice.dto.OrderResponse;
import com.kmarket.ordersservice.entity.Customer;
import com.kmarket.ordersservice.exception.ApiException;
import com.kmarket.ordersservice.repository.CustomerRepository;
import com.kmarket.ordersservice.repository.IdempotencyKeyRepository;
import com.kmarket.ordersservice.repository.OrderItemRepository;
import com.kmarket.ordersservice.repository.OrderRepository;
import com.kmarket.ordersservice.repository.OutboxEventRepository;
import com.kmarket.ordersservice.security.OrderOwnership;
import com.kmarket.ordersservice.service.OrderService;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.http.HttpStatus;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.authority.SimpleGrantedAuthority;

import java.util.List;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

@SpringBootTest
@Import({TestcontainersConfiguration.class, TestCatalogConfiguration.class,
        TestStockConfiguration.class, TestPaymentConfiguration.class})
class CustomerIdentityIntegrationTest {
    @Autowired private OrderService orderService;
    @Autowired private OrderOwnership orderOwnership;
    @Autowired private OrderRepository orderRepository;
    @Autowired private OrderItemRepository orderItemRepository;
    @Autowired private IdempotencyKeyRepository idempotencyKeyRepository;
    @Autowired private CustomerRepository customerRepository;
    @Autowired private OutboxEventRepository outboxEventRepository;
    @Autowired private TestStockConfiguration.ControllableStockClient stockClient;
    @Autowired private TestPaymentConfiguration.ControllablePaymentClient paymentClient;

    @BeforeEach
    void setUp() {
        outboxEventRepository.deleteAll();
        idempotencyKeyRepository.deleteAll();
        orderItemRepository.deleteAll();
        orderRepository.deleteAll();
        customerRepository.deleteAll();
        stockClient.outcome.set(com.kmarket.ordersservice.client.StockReservationOutcome.RESERVED);
        stockClient.commitOutcome.set(com.kmarket.ordersservice.client.StockOperationOutcome.DONE);
        paymentClient.captureOutcome.set(com.kmarket.ordersservice.client.PaymentOutcome.SUCCEEDED);
    }

    private Customer customer(int id) {
        Customer c = new Customer();
        c.setId(id);
        c.setName("User " + id);
        c.setEmail("user" + id + "+" + UUID.randomUUID() + "@market.test");
        return customerRepository.save(c);
    }

    private Authentication customerAuth(int userId) {
        return new UsernamePasswordAuthenticationToken(
                String.valueOf(userId), "n/a", List.of(new SimpleGrantedAuthority("ROLE_customer")));
    }

    private Authentication auth(int userId, String role) {
        return new UsernamePasswordAuthenticationToken(
                String.valueOf(userId), "n/a", List.of(new SimpleGrantedAuthority("ROLE_" + role)));
    }

    @Test
    void customerPersists_withExplicitlyAssignedId_matchingAuthUserId() {
        Customer saved = customer(15);
        assertThat(saved.getId()).isEqualTo(15);
        assertThat(saved.getCreatedAt()).isNotNull();
        assertThat(customerRepository.findById(15)).isPresent();
    }

    @Test
    void customer15_canCreateOrderForSelf() {
        customer(15);
        orderOwnership.assertCanCreateFor(customerAuth(15), 15);

        OrderResponse created = orderService.createOrder(UUID.randomUUID().toString(),
                new OrderCreateRequest(15, List.of(new OrderCreateRequest.Item(101, 1))));
        assertThat(created.customerId()).isEqualTo(15);
        assertThat(created.status()).isEqualTo("paid");
    }

    @Test
    void customer15_cannotCreateOrderForCustomer16() {
        assertThatThrownBy(() -> orderOwnership.assertCanCreateFor(customerAuth(15), 16))
                .isInstanceOf(ApiException.class)
                .satisfies(ex -> assertThat(((ApiException) ex).getStatus()).isEqualTo(HttpStatus.FORBIDDEN));
    }

    @Test
    void customer15_canReadOwnOrder_butNotCustomer16sOrder() {
        customer(15);
        customer(16);
        orderOwnership.assertCanReadOrNotFound(customerAuth(15), 15, 100);
        assertThatThrownBy(() -> orderOwnership.assertCanReadOrNotFound(customerAuth(15), 16, 200))
                .isInstanceOf(ApiException.class)
                .satisfies(ex -> assertThat(((ApiException) ex).getStatus()).isEqualTo(HttpStatus.NOT_FOUND));
    }

    @Test
    void customer15_listingIsScopedToOwnId() {
        Authentication me = customerAuth(15);
        Integer defaulted = orderOwnership.parseSubjectId(me);
        assertThat(defaulted).isEqualTo(15);
        orderOwnership.assertCanRead(me, 15);
        assertThatThrownBy(() -> orderOwnership.assertCanRead(me, 16))
                .isInstanceOf(ApiException.class)
                .satisfies(ex -> assertThat(((ApiException) ex).getStatus()).isEqualTo(HttpStatus.NOT_FOUND));
    }

    @Test
    void privilegedRoles_bypassOwnership() {
        orderOwnership.assertCanCreateFor(auth(1, "admin"), 15);
        orderOwnership.assertCanCreateFor(auth(2, "service_account"), 16);
        orderOwnership.assertCanReadOrNotFound(auth(1, "admin"), 999, 100);
        orderOwnership.assertCanRead(auth(2, "service_account"), 999);
        orderOwnership.assertCanRead(auth(1, "admin"), 123);
    }

    @Test
    void analystAndLogistics_mayReadAnyButNotCreateForOthers() {
        orderOwnership.assertCanReadOrNotFound(auth(3, "analyst"), 999, 100);
        orderOwnership.assertCanRead(auth(4, "logistics"), 999);
        assertThatThrownBy(() -> orderOwnership.assertCanCreateFor(auth(3, "analyst"), 15))
                .isInstanceOf(ApiException.class)
                .satisfies(ex -> assertThat(((ApiException) ex).getStatus()).isEqualTo(HttpStatus.FORBIDDEN));
    }
}
