package com.kmarket.ordersservice.repository;

import com.kmarket.ordersservice.entity.OutboxEvent;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;

public interface OutboxEventRepository extends JpaRepository<OutboxEvent, Long> {
    @Query(value = "SELECT * FROM orders.outbox WHERE published_at IS NULL "
            // SKIP LOCKED : plusieurs relais peuvent tourner sans lire les mêmes lignes.
            + "ORDER BY id LIMIT :batch FOR UPDATE SKIP LOCKED", nativeQuery = true)
    List<OutboxEvent> findPendingBatch(@Param("batch") int batch);

    long countByPublishedAtIsNull();
}
