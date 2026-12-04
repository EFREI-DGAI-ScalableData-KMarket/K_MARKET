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
    source: "Aujourd'hui : en direct, quelques secondes après chaque commande. Hier : historique du data lake, recalculé chaque nuit.",
  },
  revenue_cents: {
    title: "Chiffre d'affaires",
    definition: "Montant des commandes payées depuis minuit. Une commande annulée après paiement n'est plus comptée.",
    source: "La courbe cumule les ventes heure après heure : son dernier point est le chiffre de la carte. Aujourd'hui en direct, hier depuis le data lake.",
  },
  average_basket_cents: {
    title: 'Panier moyen',
    definition:
      "Ce qu'un client dépense en moyenne par commande payée. Avec le nombre de commandes payées, il explique le chiffre d'affaires : CA = commandes payées × panier moyen.",
    source:
      "Barres : le panier moyen de chaque heure (CA de l'heure ÷ commandes payées de l'heure), aujourd'hui et hier. Ligne : la moyenne depuis minuit, le chiffre de la carte.",
  },
  stockout: {
    title: 'Taux de rupture',
    definition: "Part des produits en vente qui n'ont plus aucune unité, tous entrepôts confondus.",
    source: "État à l'instant, lu dans les services Stock et Catalogue : pas d'historique, donc pas de comparaison avec hier.",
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
 * Chaque texte dit de quel jour il parle : « hier » est toujours nommé.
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
  if (c.yesterday === null) return { delta: null, tone: 'neutral', text: `Pas de commande payée hier ${period}` };
  return { delta: null, tone: 'neutral', text: `Hier ${period} : ${formatKpi(kpi, c.yesterday)}` };
}

/**
 * Phrase unique sous les cartes : la comparaison s'arrête à la dernière heure pleine (R5), donc ce qui s'est passé
 * depuis n'y entre qu'à l'heure suivante. Sans elle, un « −100 % » à 11 h 50 paraît faux alors qu'aucune commande
 * n'a encore été passée entre 0 h et 11 h.
 */
export function comparisonNote(until: number): string {
  const next = until + 1 === 24 ? 'minuit' : `${until + 1} h`;
  return `Écarts avec hier calculés sur les heures terminées, de 0 h à ${until} h : l'activité depuis ${until} h y entrera à ${next}.`;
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

export type BasketHour = Hour & { todayPaid: number | null; yesterdayPaid: number | null };

/**
 * Panier moyen de chaque heure : CA de l'heure ÷ commandes payées de l'heure (centimes arrondis).
 * null quand l'heure n'a aucune commande payée (pas de panier à montrer) ou qu'elle est à venir.
 * On compare des moyennes entre elles, on ne les additionne jamais.
 */
export function hourlyBasket(revenue: Hour[], paid: Hour[]): BasketHour[] {
  const ratio = (r: number | null, p: number | null) => (r === null || p === null || p === 0 ? null : Math.round(r / p));
  return revenue.map((h, i) => {
    const n = paid[i];
    return {
      hour: h.hour,
      today: ratio(h.today, n?.today ?? null),
      yesterday: ratio(h.yesterday, n?.yesterday ?? null),
      todayPaid: n?.today ?? null,
      yesterdayPaid: n?.yesterday ?? null,
    };
  });
}

/** Remplace le dernier point d'aujourd'hui par la valeur de la carte : la courbe finit exactement sur le chiffre affiché. */
export function endOnLiveValue(hours: Hour[], live: number | undefined): Hour[] {
  if (live === undefined) return hours;
  let last = -1;
  hours.forEach((h, i) => {
    if (h.today !== null) last = i;
  });
  return last < 0 ? hours : hours.map((h, i) => (i === last ? { ...h, today: live } : h));
}
