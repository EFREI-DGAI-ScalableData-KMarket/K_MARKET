import type { LogisticsSummary, ShipmentStatus } from './api';

export const pct = (rate: number) => `${(rate * 100).toLocaleString('fr-FR', { maximumFractionDigits: 1 })} %`;

/** Taux de remplissage des 24 dernières heures d'un entrepôt, dans l'ordre des heures. */
export function historyOf(summary: LogisticsSummary, warehouseId: number): number[] {
  return summary.history.filter((h) => h.warehouse_id === warehouseId).map((h) => h.fill_rate);
}

/**
 * Points d'une courbe SVG (attribut points d'un polyline) : x réparti sur la largeur, y = taux de 0 (bas) à 1 (haut),
 * borné à [0, 1]. Moins de 2 valeurs : pas de courbe.
 */
export function sparkline(values: number[], width: number, height: number): string {
  if (values.length < 2) return '';
  const step = width / (values.length - 1);
  return values
    .map((v, i) => `${round(i * step)},${round(height - Math.min(1, Math.max(0, v)) * height)}`)
    .join(' ');
}

const round = (n: number) => Math.round(n * 10) / 10;

export const SHIPMENT_ORDER: ShipmentStatus[] = ['preparing', 'shipped', 'delivered'];

/** Part de chaque statut dans les expéditions d'un entrepôt, en %, et le total (0 : pas de barre). */
export function shipmentShares(row: Record<ShipmentStatus, number>): { total: number; shares: Record<ShipmentStatus, number> } {
  const total = SHIPMENT_ORDER.reduce((sum, s) => sum + row[s], 0);
  const shares = Object.fromEntries(SHIPMENT_ORDER.map((s) => [s, total ? (row[s] / total) * 100 : 0])) as Record<
    ShipmentStatus,
    number
  >;
  return { total, shares };
}
