package com.kmarket.paymentservice.config;

import io.micrometer.observation.ObservationPredicate;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.server.observation.ServerRequestObservationContext;

/**
 * Pas d'observation (donc ni trace ni métrique HTTP) pour /actuator : Prometheus lit
 * /actuator/prometheus toutes les 5 s ; ce n'est pas du trafic, et Jaeger serait rempli
 * de traces de lecture. Spring Boot enregistre automatiquement les beans ObservationPredicate.
 */
@Configuration
public class ObservationConfig {

    @Bean
    ObservationPredicate ignoreActuatorRequests() {
        return (name, context) -> !(context instanceof ServerRequestObservationContext server
                && server.getCarrier() != null
                && server.getCarrier().getRequestURI().contains("/actuator/"));
    }
}
