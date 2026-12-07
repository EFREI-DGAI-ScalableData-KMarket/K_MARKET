package com.kmarket.ordersservice.config;

import com.kmarket.ordersservice.service.DefaultProductNameResolver;
import com.kmarket.ordersservice.service.DefaultProductPricer;
import com.kmarket.ordersservice.service.ProductNameResolver;
import com.kmarket.ordersservice.service.ProductPricer;
import org.springframework.boot.autoconfigure.condition.ConditionalOnMissingBean;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration
public class PricingConfig {
    @Bean
    @ConditionalOnMissingBean(ProductPricer.class)
    public ProductPricer productPricer() {
        return new DefaultProductPricer();
    }

    @Bean
    @ConditionalOnMissingBean(ProductNameResolver.class)
    public ProductNameResolver productNameResolver() {
        return new DefaultProductNameResolver();
    }
}
