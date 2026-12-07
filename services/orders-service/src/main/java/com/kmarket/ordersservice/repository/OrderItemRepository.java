package com.kmarket.ordersservice.repository;

import com.kmarket.ordersservice.entity.OrderItem;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;

public interface OrderItemRepository extends JpaRepository<OrderItem, Integer> {
    List<OrderItem> findByOrderIdOrderById(Integer orderId);

    boolean existsByProductId(Integer productId);
}
