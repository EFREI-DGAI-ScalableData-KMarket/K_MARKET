import { useQuery } from '@tanstack/react-query';
import { http } from '../../api/http';

type Vector = { status: 'success'; data: { resultType: 'vector'; result: { metric: Record<string, string>; value: [number, string] }[] } };
type AlertsResponse = { status: 'success'; data: { alerts: PromAlert[] } };

export type PromAlert = {
  labels: Record<string, string> & { alertname: string; job?: string; severity?: string };
  annotations: { summary?: string; description?: string };
  state: 'firing' | 'pending' | 'inactive';
  activeAt: string;
};

async function byJob(promql: string): Promise<Map<string, number | null>> {
  const res = await http<Vector>(`/v1/metrics/query?query=${encodeURIComponent(promql)}`);
  return new Map(
    res.data.result.map((r) => {
      const n = Number(r.value[1]);
      return [r.metric.job ?? '', Number.isFinite(n) ? n : null];
    }),
  );
}

const GW = (expr: string) => `label_replace(${expr}, "job", "gateway", "", "")`;
// Tant qu'un service n'a jamais renvoyé ce statut, la série n'existe pas : `or … * 0` donne alors 0 %.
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
  outbox: 'max by (job) (outbox_pending_events)',
  // Kafka (via kafka-exporter, job "kafka") : brokers joignables, messages écrits par seconde (hors topics
  // internes __*). Pas de « lag des groupes de consommateurs » : Spark garde ses offsets dans son checkpoint
  // et ne les valide pas dans Kafka (kafka_consumergroup_lag vaudrait -1) ; son retard est mesuré par le job.
  kafkaBrokers: 'max by (job) (kafka_brokers)',
  kafkaRate: 'sum by (job) (rate(kafka_topic_partition_current_offset{topic!~"__.*"}[1m]))',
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

export type Circuit = { job: string; name: string; state: string };

async function circuits(): Promise<Circuit[]> {
  const res = await http<Vector>(`/v1/metrics/query?query=${encodeURIComponent('resilience4j_circuitbreaker_state == 1')}`);
  return res.data.result
    .map((r) => ({ job: r.metric.job ?? '', name: r.metric.name ?? '', state: r.metric.state ?? '' }))
    .sort((a, b) => a.name.localeCompare(b.name));
}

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

export function useFiringAlerts() {
  return useQuery({
    queryKey: ['observability', 'firing'],
    refetchInterval: 15_000,
    queryFn: () => http<AlertsResponse>('/v1/metrics/alerts').then((r) => r.data.alerts.filter((a) => a.state === 'firing')),
  });
}

export const alertKey = (a: PromAlert) => `${a.labels.alertname}|${a.labels.job ?? ''}|${a.labels.name ?? ''}`;