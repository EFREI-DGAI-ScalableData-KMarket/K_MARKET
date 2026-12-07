import { useQuery } from '@tanstack/react-query';
import { http } from '../../api/http';

export type KpiName = 'orders' | 'orders_paid' | 'revenue_cents' | 'average_basket_cents' | 'payments_failed';

export type HistoryStatus = 'ok' | 'too_early' | 'no_history';

export type KpiComparison = { today: number | null; yesterday: number | null; change_pct: number | null };

export type DashboardSummary = {
  data_as_of: string | null;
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
  activity_alerts: {
    kind: 'payment_failures' | 'order_spike';
    observed: number;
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
  comparison: {
    status: HistoryStatus;
    until: string | null;
    history_as_of: string | null;
    kpis: Record<KpiName, KpiComparison> | null;
  };
};

export type KpiDetail = {
  kpi: KpiName;
  unit: 'count' | 'cents';
  history_status: Exclude<HistoryStatus, 'too_early'>;
  history_as_of: string | null;
  hours: { hour: number; today: number | null; yesterday: number | null }[];
};

export const STALE_AFTER_MS = 2 * 60_000;

export function useDashboardSummary() {
  return useQuery({
    queryKey: ['dashboard', 'summary'],
    queryFn: () => http<DashboardSummary>('/v1/dashboard/summary'),
    refetchInterval: 10_000,
  });
}

export function useKpiDetail(kpi: KpiName | null) {
  return useQuery({
    queryKey: ['dashboard', 'kpi', kpi],
    queryFn: () => http<KpiDetail>(`/v1/dashboard/kpi/${kpi}`),
    enabled: kpi !== null,
    refetchInterval: 10_000,
  });
}
