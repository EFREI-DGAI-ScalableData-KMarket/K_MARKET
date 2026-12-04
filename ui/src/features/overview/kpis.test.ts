import { describe, expect, it } from 'vitest';
import { comparisonNote, comparisonText, cumulative, deltaTone, endOnLiveValue, formatDelta, formatKpi, hourlyBasket } from './kpis';

const c = (change_pct: number | null) => ({ today: 1, yesterday: 1, change_pct });

describe('formatDelta', () => {
  it('signe et une décimale, à la française', () => {
    expect(formatDelta(c(8.1))?.replace(/\s/g, ' ')).toBe('+8,1 %');
    expect(formatDelta(c(-3))?.replace(/\s/g, ' ')).toMatch(/^[−-]3,0 %$/);
    expect(formatDelta(c(0))?.replace(/\s/g, ' ')).toBe('0,0 %');
  });

  it('rien quand hier vaut 0 ou manque', () => {
    expect(formatDelta(c(null))).toBeNull();
    expect(formatDelta(undefined)).toBeNull();
  });
});

describe('deltaTone', () => {
  it('hausse en vert, baisse en rouge, sinon neutre', () => {
    expect(deltaTone(c(2))).toBe('ok');
    expect(deltaTone(c(-2))).toBe('bad');
    expect(deltaTone(c(0))).toBe('neutral');
    expect(deltaTone(c(null))).toBe('neutral');
  });
});

describe('formatKpi', () => {
  it('euros pour les montants, nombre sinon', () => {
    expect(formatKpi('revenue_cents', 123_456).replace(/\s/g, ' ')).toBe('1 234,56 €');
    expect(formatKpi('orders', 1200).replace(/\s/g, ' ')).toBe('1 200');
    expect(formatKpi('orders', null)).toBe('—');
  });
});

const nbsp = (t: string | undefined) => t?.replace(/\s/g, ' ');

describe('comparisonText', () => {
  it("écart en pourcentage, avec la valeur d'hier", () => {
    const r = comparisonText('orders', { today: 162, yesterday: 149, change_pct: 8.7 }, 7);
    expect(nbsp(r?.delta ?? undefined)).toBe('+8,7 %');
    expect(r?.tone).toBe('ok');
    expect(nbsp(r?.text)).toBe(' vs hier de 0 h à 7 h (hier : 149)');
  });

  it("hier à 0 : la valeur, sans pourcentage ni « aucune donnée »", () => {
    const r = comparisonText('revenue_cents', { today: 711290, yesterday: 0, change_pct: null }, 7);
    expect(r?.delta).toBeNull();
    expect(nbsp(r?.text)).toBe('Hier de 0 h à 7 h : 0,00 €');
  });

  it('panier moyen sans commande payée hier : la phrase nomme bien hier', () => {
    expect(comparisonText('average_basket_cents', { today: 4474, yesterday: null, change_pct: null }, 7)?.text).toBe(
      'Pas de commande payée hier de 0 h à 7 h',
    );
  });
});

describe('comparisonNote', () => {
  it("dit quand l'heure en cours sera comptée", () => {
    expect(comparisonNote(11)).toBe(
      "Écarts avec hier calculés sur les heures terminées, de 0 h à 11 h : l'activité depuis 11 h y entrera à 12 h.",
    );
    expect(comparisonNote(23)).toContain('à minuit');
  });
});

describe('cumulative, hourlyBasket et endOnLiveValue', () => {
  const h = (hour: number, today: number | null, yesterday: number | null) => ({ hour, today, yesterday });

  it('cumule, et garde null pour les heures à venir', () => {
    expect(cumulative([h(0, 1, 2), h(1, 0, 3), h(2, null, 1)])).toEqual([h(0, 1, 2), h(1, 1, 5), h(2, null, 6)]);
  });

  it("panier de l'heure = CA de l'heure ÷ payées de l'heure, null sans commande payée", () => {
    const revenue = [h(0, 0, 1000), h(1, 3000, 0), h(2, 1000, 2000), h(3, null, 900)];
    const paid = [h(0, 0, 1), h(1, 1, 0), h(2, 3, 1), h(3, null, 2)];
    expect(hourlyBasket(revenue, paid)).toEqual([
      { ...h(0, null, 1000), todayPaid: 0, yesterdayPaid: 1 },
      { ...h(1, 3000, null), todayPaid: 1, yesterdayPaid: 0 },
      { ...h(2, 333, 2000), todayPaid: 3, yesterdayPaid: 1 },
      { ...h(3, null, 450), todayPaid: null, yesterdayPaid: 2 },
    ]);
  });

  it("le dernier point d'aujourd'hui prend la valeur de la carte", () => {
    expect(endOnLiveValue([h(0, 5, 1), h(1, 8, 2), h(2, null, 3)], 10)).toEqual([h(0, 5, 1), h(1, 10, 2), h(2, null, 3)]);
    expect(endOnLiveValue([h(0, null, 1)], 10)).toEqual([h(0, null, 1)]);
    expect(endOnLiveValue([h(0, 5, 1)], undefined)).toEqual([h(0, 5, 1)]);
  });
});
