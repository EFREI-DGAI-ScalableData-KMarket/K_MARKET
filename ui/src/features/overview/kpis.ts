import { formatCents } from '../../lib/format';
import type { KpiComparison, KpiName } from './api';

/** Les cartes de la Vue d'ensemble : 3 KPI comparés à la veille, plus le taux de rupture (état, sans historique). */
export type CardId = 'orders' | 'revenue_cents' | 'average_basket_cents' | 'stockout';

/**
 * Texte du panneau ouvert au clic : ce que mesure le chiffre (pour le métier), puis comment il est calculé, en une
 * phrase simple. Les règles exactes (fuseau, statuts, heures pleines) sont dans docs/kpi-definitions.md.
 */
export const DEFINITIONS: Record<CardId, { title: string; definition: string; source: string }> = {
  orders: {
    title: 'Commandes du jour',
    definition: 'Toutes les commandes passées depuis minuit, y compris celles dont le paiement a échoué.',
    source: "Aujourd'hui : en direct, quelques secondes après chaque commande. Hier : historique du data lake, recalculé toutes les 10 minutes.",
  },
  revenue_cents: {
    title: "Chiffre d'affaires",
    definition: "Montant des commandes payées depuis minuit. Une commande annulée après paiement n'est plus comptée.",
    source: "La courbe cumule les ventes heure après heure : son dernier point est le chiffre de la carte. Aujourd'hui en direct, hier depuis le data lake.",
  },
  average_basket_cents: {
    title: 'Panier moyen',
    definition: "Montant moyen d'une commande payée aujourd'hui.",
    source: "Chiffre d'affaires divisé par le nombre de commandes payées depuis minuit. La courbe montre cette moyenne heure après heure.",
  },
  stockout: {
    title: 'Taux de rupture',
    definition: "Part des produits en vente qui n'ont plus aucune unité, tous entrepôts confondus.",
    source: "État à l'instant, lu dans les services Stock et Catalogue : il n'y a pas d'historique, donc pas de comparaison avec hier.",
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

/**
 * Ligne de comparaison sous une carte, sur les heures pleines terminées des deux jours (R5) :
 * l'écart en pourcentage quand hier a une valeur, sinon la valeur d'hier telle quelle (0 commande n'est pas
 * « aucune donnée »). until : heure locale de fin de la période (7 pour « de 0 h à 7 h »).
 */
export function comparisonText(
  kpi: KpiName,
  c: KpiComparison | undefined,
  until: number,
): { delta: string | null; tone: 'ok' | 'bad' | 'neutral'; text: string } | null {
  if (!c) return null;
  const period = `de 0 h à ${until} h`;
  const delta = formatDelta(c);
  if (delta !== null) return { delta, tone: deltaTone(c), text: ` vs hier ${period} (hier : ${formatKpi(kpi, c.yesterday)})` };
  if (c.yesterday === null) return { delta: null, tone: 'neutral', text: `Hier ${period} : aucune commande payée` };
  return { delta: null, tone: 'neutral', text: `Hier ${period} : ${formatKpi(kpi, c.yesterday)}` };
}

type Hour = { hour: number; today: number | null; yesterday: number | null };

/** Cumul heure après heure ; une heure à venir (null) reste null. */
export function cumulative(hours: Hour[]): Hour[] {
  let today = 0;
  let yesterday = 0;
  return hours.map((h) => {
    if (h.today !== null) today += h.today;
    if (h.yesterday !== null) yesterday += h.yesterday;
    return { hour: h.hour, today: h.today === null ? null : today, yesterday: h.yesterday === null ? null : yesterday };
  });
}

/**
 * Panier moyen depuis minuit, heure après heure : chiffre d'affaires cumulé ÷ commandes payées cumulées
 * (jamais une moyenne des paniers horaires). null tant qu'aucune commande n'est payée.
 */
export function cumulativeBasket(revenue: Hour[], paid: Hour[]): Hour[] {
  const rev = cumulative(revenue);
  const n = cumulative(paid);
  const ratio = (r: number | null, p: number | null) => (r === null || p === null || p === 0 ? null : Math.round(r / p));
  return rev.map((h, i) => ({ hour: h.hour, today: ratio(h.today, n[i]?.today ?? null), yesterday: ratio(h.yesterday, n[i]?.yesterday ?? null) }));
}
