package com.kmarket.ordersservice.repository;

import com.kmarket.ordersservice.entity.Order;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.JpaSpecificationExecutor;

import java.time.OffsetDateTime;
import java.util.Collection;
import java.util.List;

public interface OrderRepository
        extends JpaRepository<Order, Integer>, JpaSpecificationExecutor<Order> {
    List<Order> findByStatusInAndCreatedAtBeforeOrderByCreatedAtAsc(Collection<String> statuses,
                                                                    OffsetDateTime before,
                                                                    Pageable page);
}
