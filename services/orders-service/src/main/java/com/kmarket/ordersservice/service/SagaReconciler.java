package com.kmarket.ordersservice.service;

import com.kmarket.ordersservice.domain.OrderStatus;
import com.kmarket.ordersservice.entity.Order;
import com.kmarket.ordersservice.metrics.TaskHeartbeat;
import com.kmarket.ordersservice.security.AuditLog;
import com.kmarket.ordersservice.repository.OrderRepository;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.data.domain.PageRequest;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.time.Duration;
import java.time.OffsetDateTime;
import java.util.List;

@Component
@ConditionalOnProperty(name = "orders.reconciler.enabled", havingValue = "true", matchIfMissing = true)
public class SagaReconciler {
    private static final Logger log = LoggerFactory.getLogger(SagaReconciler.class);
    private static final List<String> STUCK = List.of(OrderStatus.PENDING.value(), OrderStatus.STOCK_RESERVED.value());

    private final OrderRepository orderRepository;
    private final OrderService orderService;
    private final MeterRegistry meterRegistry;
    private final TaskHeartbeat heartbeat;
    private final Duration minAge;
    private final int batchSize;

    public SagaReconciler(OrderRepository orderRepository,
                          OrderService orderService,
                          MeterRegistry meterRegistry,
                          TaskHeartbeat heartbeat,
                          @Value("${orders.reconciler.min-age-seconds:120}") long minAgeSeconds,
                          @Value("${orders.reconciler.batch-size:50}") int batchSize) {
        this.orderRepository = orderRepository;
        this.orderService = orderService;
        this.meterRegistry = meterRegistry;
        this.heartbeat = heartbeat;
        this.minAge = Duration.ofSeconds(minAgeSeconds);
        this.batchSize = batchSize;
    }

    @Scheduled(fixedDelayString = "${orders.reconciler.poll-ms:60000}",
               initialDelayString = "${orders.reconciler.initial-delay-ms:60000}")
    public int reconcileStuckOrders() {
        return reconcileOlderThan(minAge);
    }

    public int reconcileOlderThan(Duration age) {
        List<Integer> ids = orderRepository.findByStatusInAndCreatedAtBeforeOrderByCreatedAtAsc(
                        STUCK, OffsetDateTime.now().minus(age), PageRequest.of(0, batchSize))
                .stream().map(Order::getId).toList();
        for (Integer id : ids) {
            String outcome;
            try {
                outcome = orderService.reconcile(id);
                log.info("Réconciliation de la commande {} : {}", id, outcome);
                AuditLog.system("reconcileOrder", "commande#" + id, "statut atteint : " + outcome);
            } catch (RuntimeException ex) {
                outcome = "error";
                log.warn("Réconciliation de la commande {} impossible : {}", id, ex.getMessage());
            }
            Counter.builder("kmarket_saga_reconciled")
                    .description("Commandes bloquées reprises par la réconciliation, par statut atteint")
                    .tag("outcome", outcome)
                    .register(meterRegistry)
                    .increment();
        }
        heartbeat.success("saga_reconciler");
        return ids.size();
    }
}
