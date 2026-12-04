import { useQuery } from '@tanstack/react-query';
import { http } from '../../api/http';

/** KPI comparables à la veille (contrat : KpiName). */
export type KpiName = 'orders' | 'orders_paid' | 'revenue_cents' | 'average_basket_cents' | 'payments_failed';

/** ok : veille dans le lake ; too_early : avant 01:00 ; no_history : veille pas encore calculée ou lake injoignable. */
export type HistoryStatus = 'ok' | 'too_early' | 'no_history';

export type KpiComparison = { today: number | null; yesterday: number | null; change_pct: number | null };

/** Contrat : contracts/dashboard.openapi.yaml (GET /v1/dashboard/summary, service dashboard). */
export type DashboardSummary = {
  /** Dernier événement traité par le flux */
  data_as_of: string | null;
  /** Dernier signal de vie du job (toutes les 15 s, même sans événement) */
  stream_alive_at: string | null;
  today: {
    orders: number;
    orders_paid: number;
    revenue_cents: number;
    average_basket_cents: number | null;
    payments_failed: number;
  };
  hourly: { hour: string; orders: number; revenue_cents: number }[];
  stock_alerts: {
    product_id: number;
    remaining_units: number;
    units_per_minute: number;
    minutes_left: number;
    raised_at: string;
  }[];
  /** Échecs de paiement et pic de commandes en cours (5 dernières minutes, job temps réel). */
  activity_alerts: {
    kind: 'payment_failures' | 'order_spike';
    /** Refus (payment_failures) ou commandes (order_spike) sur 5 min */
    observed: number;
    /** % de paiements refusés, ou moyenne par 5 min de l'heure précédente */
    reference: number;
    raised_at: string;
  }[];
  warehouses: {
    warehouse_id: number;
    used_units: number;
    capacity_units: number;
    fill_rate: number;
    near_full: boolean;
    near_full_since: string | null;
    measured_at: string;
  }[];
  /** Écart avec la veille sur les heures pleines terminées (docs/kpi-definitions.md, R5). */
  comparison: {
    status: HistoryStatus;
    until: string | null;
    history_as_of: string | null;
    kpis: Record<KpiName, KpiComparison> | null;
  };
};

/** GET /v1/dashboard/kpi/{kpi} : 24 heures locales, aujourd'hui (flux) et hier (lake). */
export type KpiDetail = {
  kpi: KpiName;
  unit: 'count' | 'cents';
  history_status: Exclude<HistoryStatus, 'too_early'>;
  history_as_of: string | null;
  hours: { hour: number; today: number | null; yesterday: number | null }[];
};

/** Le job envoie un signal de vie toutes les 15 s : sans signal depuis 2 min, le flux est considéré comme arrêté. */
export const STALE_AFTER_MS = 2 * 60_000;

export function useDashboardSummary() {
  return useQuery({
    queryKey: ['dashboard', 'summary'],
    queryFn: () => http<DashboardSummary>('/v1/dashboard/summary'),
    refetchInterval: 10_000,
  });
}
/** Détail d'un KPI, chargé seulement quand son panneau est ouvert ; même rythme que les cartes (10 s). */
export function useKpiDetail(kpi: KpiName | null) {
  return useQuery({
    queryKey: ['dashboard', 'kpi', kpi],
    queryFn: () => http<KpiDetail>(`/v1/dashboard/kpi/${kpi}`),
    enabled: kpi !== null,
    refetchInterval: 10_000,
  });
}
