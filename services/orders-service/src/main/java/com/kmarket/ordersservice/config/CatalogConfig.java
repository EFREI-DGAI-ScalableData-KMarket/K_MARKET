package com.kmarket.ordersservice.config;

import com.kmarket.ordersservice.catalog.CatalogGraphQlClient;
import com.kmarket.ordersservice.catalog.ProductCatalog;
import com.kmarket.ordersservice.catalog.UnconfiguredProductCatalog;
import com.kmarket.ordersservice.client.ResilientProductCatalog;
import com.kmarket.ordersservice.client.ServiceTokenProvider;
import io.github.resilience4j.bulkhead.BulkheadRegistry;
import io.github.resilience4j.circuitbreaker.CircuitBreaker;
import io.github.resilience4j.circuitbreaker.CircuitBreakerConfig;
import io.github.resilience4j.circuitbreaker.CircuitBreakerRegistry;
import io.github.resilience4j.retry.Retry;
import io.github.resilience4j.retry.RetryConfig;
import io.github.resilience4j.retry.RetryRegistry;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.boot.autoconfigure.condition.ConditionalOnMissingBean;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.env.Environment;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.web.client.RestClient;

import java.net.http.HttpClient;
import java.time.Duration;

@Configuration
public class CatalogConfig {
    private static final Logger log = LoggerFactory.getLogger(CatalogConfig.class);

    private static final Duration CONNECT_TIMEOUT = Duration.ofSeconds(2);
    private static final Duration READ_TIMEOUT = Duration.ofSeconds(5);

    @Bean
    @ConditionalOnMissingBean(ProductCatalog.class)
    public ProductCatalog productCatalog(ObjectProvider<RestClient.Builder> builder, Environment env,
                                         CircuitBreakerRegistry cbRegistry, RetryRegistry retryRegistry,
                                         BulkheadRegistry bulkheadRegistry) {
        String baseUrl = env.getProperty("catalog.base-url", "").trim();
        if (baseUrl.isEmpty()) {
            log.warn("catalog.base-url is not set: POST /orders will fail with 502 until "
                    + "CATALOG_BASE_URL is configured and the Catalog service is reachable.");
            return new UnconfiguredProductCatalog();
        }

        HttpClient httpClient = HttpClient.newBuilder()
                // Sinon l'en-tête d'upgrade h2c est envoyé à uvicorn (catalog-service).
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(CONNECT_TIMEOUT)
                .build();

        JdkClientHttpRequestFactory requestFactory = new JdkClientHttpRequestFactory(httpClient);
        requestFactory.setReadTimeout(READ_TIMEOUT);

        RestClient.Builder restClientBuilder = builder.getIfAvailable(RestClient::builder)
                .clone()
                .requestFactory(requestFactory);

        String authBaseUrl = env.getProperty("auth.base-url", "").trim();
        String apiKey = env.getProperty("orders.api-key", "").trim();
        ServiceTokenProvider tokenProvider = new ServiceTokenProvider(restClientBuilder, authBaseUrl, apiKey);

        CatalogGraphQlClient real = new CatalogGraphQlClient(restClientBuilder, baseUrl + "/catalog", tokenProvider);

        CircuitBreaker cb = cbRegistry.circuitBreaker("catalog", CircuitBreakerConfig.from(
                cbRegistry.getConfiguration("catalog").orElse(cbRegistry.getDefaultConfig()))
                .recordException(ResilientProductCatalog::isTransient).build());
        Retry retry = retryRegistry.retry("catalog", RetryConfig.from(
                retryRegistry.getConfiguration("catalog").orElse(retryRegistry.getDefaultConfig()))
                .retryOnException(ResilientProductCatalog::isTransient).build());
        return new ResilientProductCatalog(real, cb, retry, bulkheadRegistry.bulkhead("catalog"));
    }
}
