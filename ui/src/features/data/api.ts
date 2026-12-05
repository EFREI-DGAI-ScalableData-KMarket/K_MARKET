import { useQuery } from '@tanstack/react-query';
import { http } from '../../api/http';

/**
 * Page « Données » : tâches planifiées (Prometheus) et catalogue du lake (dashboard-service).
 *
 * Chaque tâche publie `kmarket_task_last_success_timestamp_seconds{task}` (secondes depuis 1970) dans le service
 * qui la fait tourner ; l'alerte TaskLate (alerts.yml) applique les mêmes seuils que TASKS ci-dessous.
 */
type Vector = { data: { result: { metric: Record<string, string>; value: [number, string] }[] } };

export type Schedule = { kind: 'daily'; hourUtc: number } | { kind: 'every'; minutes: number };

export type TaskDef = {
  task: string;
  label: string;
  detail: string;
  service: string;
  schedule: Schedule;
  /** Au-delà, la tâche est « en retard » (mêmes seuils que l'alerte TaskLate). */
  lateAfterMinutes: number;
  startup?: boolean;
};

/** Horaires par défaut du docker-compose (exports à 2 h UTC, pipeline toutes les 10 min…). */
export const TASKS: TaskDef[] = [
  { task: 'orders_export', label: 'Export des commandes', detail: 'PostgreSQL (orders) → raw/orders', service: 'orders-service',
    schedule: { kind: 'daily', hourUtc: 2 }, lateAfterMinutes: 26 * 60, startup: true },
  { task: 'catalog_export', label: 'Export du catalogue', detail: 'MongoDB → raw/catalog', service: 'catalog-service',
    schedule: { kind: 'daily', hourUtc: 2 }, lateAfterMinutes: 26 * 60, startup: true },
  { task: 'warehouses_export', label: 'Export des entrepôts', detail: 'PostgreSQL (inventory) → raw/inventory/warehouses', service: 'stock-service',
    schedule: { kind: 'daily', hourUtc: 2 }, lateAfterMinutes: 26 * 60, startup: true },
  { task: 'lake_pipeline', label: 'Pipeline du lake', detail: 'raw → staging → curated → consumption, puis le catalogue', service: 'lake-scheduler',
    schedule: { kind: 'every', minutes: 10 }, lateAfterMinutes: 30 },
  { task: 'saga_reconciler', label: 'Réconciliation de la saga', detail: 'commandes bloquées après une issue incertaine', service: 'orders-service',
    schedule: { kind: 'every', minutes: 1 }, lateAfterMinutes: 5 },
  { task: 'outbox_purge', label: "Purge de l'outbox du stock", detail: 'événements publiés depuis plus de 7 jours', service: 'stock-outbox-relay',
    schedule: { kind: 'every', minutes: 60 }, lateAfterMinutes: 180 },
];

export type TaskStatus = 'ok' | 'late' | 'never';

/** Prochaine exécution prévue (null si inconnue) et statut, à l'instant `now` (ms). */
export function taskState(def: TaskDef, lastSuccessMs: number | undefined, now = Date.now()): { status: TaskStatus; next: number | null } {
  let next: number | null = null;
  if (def.schedule.kind === 'daily') {
    const d = new Date(now);
    const at = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate(), def.schedule.hourUtc);
    next = at > now ? at : at + 86_400_000;
  } else if (lastSuccessMs !== undefined) {
    next = lastSuccessMs + def.schedule.minutes * 60_000;
  }
  if (lastSuccessMs === undefined) return { status: 'never', next };
  return { status: now - lastSuccessMs > def.lateAfterMinutes * 60_000 ? 'late' : 'ok', next };
}

/** Dernière réussite de chaque tâche (ms), rafraîchie toutes les 15 s. */
export function useTaskHeartbeats() {
  return useQuery({
    queryKey: ['data', 'tasks'],
    refetchInterval: 15_000,
    queryFn: async () => {
      const q = 'max by (task) (kmarket_task_last_success_timestamp_seconds)';
      const res = await http<Vector>(`/v1/metrics/query?query=${encodeURIComponent(q)}`);
      return new Map(res.data.result.map((r) => [r.metric.task ?? '', Number(r.value[1]) * 1000]));
    },
  });
}

export type DatasetEntry = {
  dataset_name: string;
  zone: 'raw' | 'staging' | 'curated' | 'consumption' | string;
  path: string;
  source_service: string | null;
  business_owner: string | null;
  technical_owner: string | null;
  description: string | null;
  pii_fields: string | null;
  /** json : dossier raw (fichiers tels qu'ils arrivent, sans version Delta) */
  format: 'delta' | 'json';
  file_count: number | null;
  row_count: number | null;
  delta_version: number | null;
  last_updated_at: string | null;
  catalog_updated_at: string | null;
};

/** GET /v1/dashboard/data-catalog : catalogue du lake (metadata/data_catalog, écrit par le pipeline). */
export function useDataCatalog() {
  return useQuery({
    queryKey: ['data', 'catalog'],
    refetchInterval: 60_000,
    queryFn: () => http<{ status: 'ok' | 'unavailable'; datasets: DatasetEntry[] }>('/v1/dashboard/data-catalog'),
  });
}
