import type { LogisticsSummary } from './api';

export const pct = (rate: number) => `${(rate * 100).toLocaleString('fr-FR', { maximumFractionDigits: 1 })} %`;

export function historyOf(summary: LogisticsSummary, warehouseId: number): number[] {
  return summary.history.filter((h) => h.warehouse_id === warehouseId).map((h) => h.fill_rate);
}

export function sparkline(values: number[], width: number, height: number): string {
  if (values.length < 2) return '';
  const step = width / (values.length - 1);
  return values
    .map((v, i) => `${round(i * step)},${round(height - Math.min(1, Math.max(0, v)) * height)}`)
    .join(' ');
}

const round = (n: number) => Math.round(n * 10) / 10;
