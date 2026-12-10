import { formatCents } from '../../lib/format';
import type { KpiComparison, KpiName } from './api';

export type CardId = 'orders' | 'revenue_cents' | 'average_basket_cents' | 'stockout';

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

export function formatKpi(kpi: KpiName, value: number | null): string {
  if (value === null) return '—';
  return kpi === 'revenue_cents' || kpi === 'average_basket_cents' ? formatCents(value) : value.toLocaleString('fr-FR');
}

const SIGNED = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 1, minimumFractionDigits: 1, signDisplay: 'exceptZero' });

export function formatDelta(c: KpiComparison | undefined): string | null {
  if (!c || c.change_pct === null) return null;
  return `${SIGNED.format(c.change_pct)} %`;
}

export function deltaTone(c: KpiComparison | undefined): 'ok' | 'bad' | 'neutral' {
  if (!c || c.change_pct === null || c.change_pct === 0) return 'neutral';
  return c.change_pct > 0 ? 'ok' : 'bad';
}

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

export function comparisonNote(until: number): string {
  const next = until + 1 === 24 ? 'minuit' : `${until + 1} h`;
  return `Écarts avec hier calculés sur les heures terminées, de 0 h à ${until} h : l'activité depuis ${until} h y entrera à ${next}.`;
}

type Hour = { hour: number; today: number | null; yesterday: number | null };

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

export function endOnLiveValue(hours: Hour[], live: number | undefined): Hour[] {
  if (live === undefined) return hours;
  let last = -1;
  hours.forEach((h, i) => {
    if (h.today !== null) last = i;
  });
  return last < 0 ? hours : hours.map((h, i) => (i === last ? { ...h, today: live } : h));
}
