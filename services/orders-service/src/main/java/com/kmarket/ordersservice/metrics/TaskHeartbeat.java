package com.kmarket.ordersservice.metrics;

import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.MeterRegistry;
import org.springframework.stereotype.Component;

import java.time.Instant;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicLong;

/**
 * Heure de la dernière réussite de chaque tâche planifiée, publiée pour Prometheus :
 * {@code kmarket_task_last_success_timestamp_seconds{task}} (secondes depuis 1970). Même métrique dans les
 * services Python (catalog, stock, relais, planificateur du lake) : la page « Données » et l'alerte
 * {@code TaskLate} lisent toutes les tâches de la même façon. Valeur en mémoire : après un redémarrage, la
 * tâche réapparaît à sa prochaine réussite (d'où l'export de rattrapage au démarrage).
 */
@Component
public class TaskHeartbeat {

    private final MeterRegistry registry;
    private final Map<String, AtomicLong> lastSuccess = new ConcurrentHashMap<>();

    public TaskHeartbeat(MeterRegistry registry) {
        this.registry = registry;
    }

    public void success(String task) {
        lastSuccess.computeIfAbsent(task, t -> {
            AtomicLong value = new AtomicLong();
            Gauge.builder("kmarket_task_last_success_timestamp_seconds", value, AtomicLong::get)
                    .description("Heure (epoch, s) de la dernière réussite d'une tâche planifiée")
                    .tag("task", t)
                    .register(registry);
            return value;
        }).set(Instant.now().getEpochSecond());
    }
}
