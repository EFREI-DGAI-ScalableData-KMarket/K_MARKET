import { describe, expect, it } from 'vitest';
import { capacityCheck } from './capacity';

const w = { id: 1, name: 'Lille', capacity_units: 1000, used_units: 850, fill_rate: 0.85, status: 'normal' as const };
const nbsp = (t: string | undefined) => t?.replace(/\s/g, ' ');

describe('capacityCheck', () => {
  it('place libre et taux après ajout', () => {
    const c = capacityCheck(w, 100);
    expect(c?.free).toBe(150);
    expect(c?.over).toBe(false);
    expect(c?.nearFull).toBe(true);
    expect(nbsp(c?.text)).toBe('Lille : 85 % → 95 % · 150 places libres');
  });

  it('au-delà de la capacité : over', () => {
    expect(capacityCheck(w, 151)?.over).toBe(true);
    expect(capacityCheck(w, 150)?.over).toBe(false);
  });

  it('une baisse ne change pas le taux affiché', () => {
    expect(capacityCheck(w, -10)?.nearFull).toBe(false);
    expect(capacityCheck(undefined, 1)).toBeNull();
  });
});
