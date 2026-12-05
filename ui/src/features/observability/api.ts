import { useQuery } from '@tanstack/react-query';
import { http } from '../../api/http';

/**
 * Lecture de Prometheus via la gateway :
 *   GET /v1/metrics/query?query=…  →  Prometheus /api/v1/query   (valeur instantanée)
 *   GET /v1/metrics/alerts         →  Prometheus /api/v1/alerts  (alertes de alerts.yml)
 */
type Vector = { status: 'success'; data: { resultType: 'vector'; result: { metric: Record<string, string>; value: [number, string] }[] } };
type AlertsResponse = { status: 'success'; data: { alerts: PromAlert[] } };

export type PromAlert = {
  labels: Record<string, string> & { alertname: string; job?: string; severity?: string };
  annotations: { summary?: string; description?: string };
  state: 'firing' | 'pending' | 'inactive';
  activeAt: string;
};

/** Résultat d'une requête PromQL regroupé par `job` (NaN, par exemple 0/0 sans trafic, devient null). */
async function byJob(promql: string): Promise<Map<string, number | null>> {
  const res = await http<Vector>(`/v1/metrics/query?query=${encodeURIComponent(promql)}`);
  return new Map(
    res.data.result.map((r) => {
      const n = Number(r.value[1]);
      return [r.metric.job ?? '', Number.isFinite(n) ? n : null];
    }),
  );
}

// Services (Python et Java) : règles d'enregistrement de alerts.yml, les mêmes que les alertes et Grafana
//   job_status:http_requests:rate1m (req/s par job et classe de statut), job:http_request_duration_seconds:p95_1m.
// Gateway (Traefik) : ses métriques d'entrypoint, renommées ici en job="gateway" pour tenir sur la même ligne du tableau.
const GW = (expr: string) => `label_replace(${expr}, "job", "gateway", "", "")`;
/**
 * Part des réponses d'une classe de statut ("5xx", "4xx"). Tant qu'un service n'a jamais renvoyé ce statut,
 * la série n'existe pas : le `or … * 0` donne alors 0 % au lieu d'un résultat vide.
 */
const RATE = 'job_status:http_requests:rate1m';
const share = (cls: '5xx' | '4xx', traefikCode: string) =>
  `(sum by (job) (${RATE}{status="${cls}"}) or sum by (job) (${RATE}) * 0)` +
  ` / sum by (job) (${RATE})` +
  ` or ${GW(`(sum(rate(traefik_entrypoint_requests_total{entrypoint="web",code=~"${traefikCode}"}[1m])) or sum(rate(traefik_entrypoint_requests_total{entrypoint="web"}[1m])) * 0) / sum(rate(traefik_entrypoint_requests_total{entrypoint="web"}[1m]))`)}`;

const QUERIES = {
  up: 'up',
  rps: `sum by (job) (${RATE}) or ${GW('sum(rate(traefik_entrypoint_requests_total{entrypoint="web"}[1m]))')}`,
  errorRate: share('5xx', '5..'),
  clientErrorRate: share('4xx', '4..'),
  p95:
    `job:http_request_duration_seconds:p95_1m` +
    ` or ${GW('histogram_quantile(0.95, sum by (le) (rate(traefik_entrypoint_request_duration_seconds_bucket{entrypoint="web"}[1m])))')}`,
  // Relais outbox : pas de trafic HTTP, on suit sa file d'attente (alerte OutboxBacklog au-delà de 100).
  outbox: 'max by (job) (outbox_pending_events)',
  // Kafka (via kafka-exporter, job "kafka") : brokers joignables, messages écrits par seconde (hors topics
  // internes __*). Pas de « lag des groupes de consommateurs » : Spark garde ses offsets dans son checkpoint
  // et ne les valide pas dans Kafka (kafka_consumergroup_lag vaudrait -1) ; son retard est mesuré par le job.
  kafkaBrokers: 'max by (job) (kafka_brokers)',
  kafkaRate: 'sum by (job) (rate(kafka_topic_partition_current_offset{topic!~"__.*"}[1m]))',
  // Flux Spark (job "spark-realtime", métriques publiées par realtime.py) : mêmes calculs que les alertes
  // StreamLag (> 1 000 messages) et StreamSlow (p95 > 5 s sur 5 min).
  streamRate: 'sum by (job) (kmarket_stream_input_rows_per_second)',
  streamP95: 'histogram_quantile(0.95, sum by (job, le) (rate(kmarket_stream_event_latency_seconds_bucket[5m])))',
  streamLag: 'max by (job) (kmarket_stream_kafka_offsets_behind)',
};

export type Health = {
  up: Map<string, number | null>;
  rps: Map<string, number | null>;
  errorRate: Map<string, number | null>;
  clientErrorRate: Map<string, number | null>;
  p95: Map<string, number | null>;
  outbox: Map<string, number | null>;
  kafkaBrokers: Map<string, number | null>;
  kafkaRate: Map<string, number | null>;
  streamRate: Map<string, number | null>;
  streamP95: Map<string, number | null>;
  streamLag: Map<string, number | null>;
  circuits: Circuit[];
  alerts: PromAlert[];
  at: Date;
};

/** Circuit breaker Resilience4j (orders-service → catalog, stock, payment) et son état courant. */
export type Circuit = { job: string; name: string; state: string };

/** État courant de chaque circuit : la jauge vaut 1 pour l'état en cours, 0 pour les autres. */
async function circuits(): Promise<Circuit[]> {
  const res = await http<Vector>(`/v1/metrics/query?query=${encodeURIComponent('resilience4j_circuitbreaker_state == 1')}`);
  return res.data.result
    .map((r) => ({ job: r.metric.job ?? '', name: r.metric.name ?? '', state: r.metric.state ?? '' }))
    .sort((a, b) => a.name.localeCompare(b.name));
}

/** Santé des services, rafraîchie toutes les 5 s (l'intervalle de collecte de Prometheus). */
export function useHealth() {
  return useQuery({
    queryKey: ['observability', 'health'],
    refetchInterval: 5_000,
    queryFn: async (): Promise<Health> => {
      const [up, rps, errorRate, clientErrorRate, p95, outbox, kafkaBrokers, kafkaRate, streamRate, streamP95, streamLag, circuitStates, alerts] =
        await Promise.all([
        byJob(QUERIES.up),
        byJob(QUERIES.rps),
        byJob(QUERIES.errorRate),
        byJob(QUERIES.clientErrorRate),
        byJob(QUERIES.p95),
        byJob(QUERIES.outbox),
        byJob(QUERIES.kafkaBrokers),
        byJob(QUERIES.kafkaRate),
        byJob(QUERIES.streamRate),
        byJob(QUERIES.streamP95),
        byJob(QUERIES.streamLag),
        circuits(),
        http<AlertsResponse>('/v1/metrics/alerts').then((r) => r.data.alerts),
      ]);
      return {
        up, rps, errorRate, clientErrorRate, p95, outbox, kafkaBrokers, kafkaRate, streamRate, streamP95, streamLag,
        circuits: circuitStates, alerts, at: new Date(),
      };
    },
  });
}

/**
 * Alertes Prometheus déclenchées, pour le menu (toutes les pages) : une seule requête légère toutes les 15 s.
 * L'onglet Observabilité, lui, interroge tout toutes les 5 s.
 */
export function useFiringAlerts() {
  return useQuery({
    queryKey: ['observability', 'firing'],
    refetchInterval: 15_000,
    queryFn: () => http<AlertsResponse>('/v1/metrics/alerts').then((r) => r.data.alerts.filter((a) => a.state === 'firing')),
  });
}

/** Clé stable d'une alerte : nom + composant (+ circuit pour CircuitOpen, une alerte par circuit). */
export const alertKey = (a: PromAlert) => `${a.labels.alertname}|${a.labels.job ?? ''}|${a.labels.name ?? ''}`;