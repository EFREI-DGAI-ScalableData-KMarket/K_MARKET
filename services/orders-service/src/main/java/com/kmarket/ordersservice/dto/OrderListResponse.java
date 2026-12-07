package com.kmarket.ordersservice.dto;

import java.util.List;

public record OrderListResponse(
        List<OrderResponse> items,
        long total) {
}
