import { describe, expect, it } from 'vitest';
import type { LogisticsSummary } from './api';
import { donutSegments, historyOf, pct, shipmentCounts, shipmentShares, sparkline } from './fill';

describe('remplissage', () => {
  it('affiche un taux en pourcentage', () => {
    expect(pct(0.9234)).toMatch(/^92,3\s%$/);
  });

  it('garde l’historique d’un seul entrepôt, dans l’ordre', () => {
    const s = {
      history: [
        { warehouse_id: 1, hour: 'a', fill_rate: 0.5 },
        { warehouse_id: 2, hour: 'a', fill_rate: 0.9 },
        { warehouse_id: 1, hour: 'b', fill_rate: 0.6 },
      ],
    } as LogisticsSummary;
    expect(historyOf(s, 1)).toEqual([0.5, 0.6]);
  });

  it('place la courbe de bas (0) en haut (1), bornée', () => {
    expect(sparkline([0, 0.5, 1.2], 100, 40)).toBe('0,40 50,20 100,0');
    expect(sparkline([0.5], 100, 40)).toBe('');
  });

  it('répartit les expéditions par statut', () => {
    expect(shipmentShares({ preparing: 1, shipped: 1, delivered: 2 })).toEqual({
      total: 4,
      shares: { preparing: 25, shipped: 25, delivered: 50 },
    });
    expect(shipmentShares({ preparing: 0, shipped: 0, delivered: 0 }).total).toBe(0);
  });
});

describe('camembert des expéditions', () => {
  const rows = [
    { warehouse_id: 1, preparing: 2, shipped: 1, delivered: 1 },
    { warehouse_id: 2, preparing: 0, shipped: 0, delivered: 4 },
  ];

  it('additionne tous les entrepôts, ou un seul', () => {
    expect(shipmentCounts(rows, null)).toEqual({ preparing: 2, shipped: 1, delivered: 5 });
    expect(shipmentCounts(rows, 2)).toEqual({ preparing: 0, shipped: 0, delivered: 4 });
  });

  it('enchaîne les arcs dans l’ordre des statuts, sans arc pour un statut vide', () => {
    expect(donutSegments({ preparing: 1, shipped: 0, delivered: 3 }, 100)).toEqual([
      { status: 'preparing', length: 25, offset: 0 },
      { status: 'delivered', length: 75, offset: 25 },
    ]);
    expect(donutSegments({ preparing: 0, shipped: 0, delivered: 0 }, 100)).toEqual([]);
  });
});
