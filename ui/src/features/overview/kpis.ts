import { formatCents } from '../../lib/format';
import type { KpiComparison, KpiName } from './api';

/** Les cartes de la Vue d'ensemble : 3 KPI comparés à la veille, plus le taux de rupture (état, sans historique). */
export type CardId = 'orders' | 'revenue_cents' | 'average_basket_cents' | 'stockout';

/** Définition et source affichées au clic (règles : docs/kpi-definitions.md). */
export const DEFINITIONS: Record<CardId, { title: string; definition: string; source: string }> = {
  orders: {
    title: 'Commandes du jour',
    definition: 'Commandes créées depuis minuit (heure de Paris), quel que soit leur statut : refusées et paiements en échec compris.',
    source: "Aujourd'hui : flux temps réel (événements order_placed, Kafka → Spark, fenêtres d'une minute). Hier : data lake (consumption/sales_hourly, calculé chaque nuit).",
  },
  revenue_cents: {
    title: "Chiffre d'affaires",
    definition: 'Somme des commandes payées (payée, en préparation, expédiée, livrée), créées depuis minuit. Une commande payée puis annulée est retirée.',
    source: "Aujourd'hui : flux temps réel (passages à « payée » et annulations après paiement). Hier : data lake, mêmes règles.",
  },
  average_basket_cents: {
    title: 'Panier moyen',
    definition: "Chiffre d'affaires ÷ commandes payées, sur la même période. Calculé à partir des sommes, jamais comme une moyenne de moyennes.",
    source: "Calculé par l'API à partir des deux chiffres précédents, aujourd'hui comme hier.",
  },
  stockout: {
    title: 'Taux de rupture',
    definition: "Produits en vente dont le stock total (tous entrepôts) vaut 0 ÷ produits en vente. C'est un état à l'instant, pas un cumul.",
    source: "Services Stock (stocks bas) et Catalogue (produits actifs). Pas d'historique conservé : pas de comparaison avec la veille.",
  },
};

/** Unité d'affichage de chaque KPI comparable. */
export function formatKpi(kpi: KpiName, value: number | null): string {
  if (value === null) return '—';
  return kpi === 'revenue_cents' || kpi === 'average_basket_cents' ? formatCents(value) : value.toLocaleString('fr-FR');
}

const SIGNED = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 1, minimumFractionDigits: 1, signDisplay: 'exceptZero' });

/** « +8,1 % », « −3,0 % », « 0,0 % » ; null quand l'écart n'est pas calculable (hier = 0 ou absent). */
export function formatDelta(c: KpiComparison | undefined): string | null {
  if (!c || c.change_pct === null) return null;
  return `${SIGNED.format(c.change_pct)} %`;
}

/** Sens de l'écart pour la couleur : une hausse est bonne pour ces trois KPI. */
export function deltaTone(c: KpiComparison | undefined): 'ok' | 'bad' | 'neutral' {
  if (!c || c.change_pct === null || c.change_pct === 0) return 'neutral';
  return c.change_pct > 0 ? 'ok' : 'bad';
}
