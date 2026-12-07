package com.kmarket.authservice.dto;

public record HealthResponse(
        String status,
        String version) {
    public static HealthResponse ok() {
        return new HealthResponse("ok", "v1");
    }
}
