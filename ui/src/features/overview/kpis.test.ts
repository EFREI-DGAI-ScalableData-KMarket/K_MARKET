import { describe, expect, it } from 'vitest';
import { deltaTone, formatDelta, formatKpi } from './kpis';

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
