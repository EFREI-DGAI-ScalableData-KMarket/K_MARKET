import { beforeEach, describe, expect, it, vi } from 'vitest';
import { attemptKey } from './checkout';

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

// Tests sans navigateur : sessionStorage remplacé par une Map.
beforeEach(() => {
  const store = new Map<string, string>();
  vi.stubGlobal('sessionStorage', {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
});

describe('attemptKey', () => {
  const cartA = [
    { product_id: 3, quantity: 1 },
    { product_id: 7, quantity: 2 },
  ];

  it('produit un UUID v4', () => {
    expect(attemptKey(42, cartA)).toMatch(UUID);
  });

  it('garde la même clé pour le même panier (nouvel essai)', () => {
    expect(attemptKey(42, cartA)).toBe(attemptKey(42, cartA));
  });

  it("ne dépend pas de l'ordre des lignes", () => {
    const k = attemptKey(42, cartA);
    expect(attemptKey(42, [...cartA].reverse())).toBe(k);
  });

  it('change de clé si le panier ou le client change', () => {
    const k = attemptKey(42, cartA);
    expect(attemptKey(42, [{ product_id: 3, quantity: 2 }, { product_id: 7, quantity: 2 }])).not.toBe(k);
    expect(attemptKey(43, cartA)).not.toBe(k);
  });
});

describe('errorResult : étape de la saga en cause', () => {
  it('stock insuffisant, paiement refusé, issue inconnue', async () => {
    const { errorResult } = await import('./checkout');
    const { ApiError } = await import('../../api/http');
    expect(errorResult(new ApiError(422, 'INSUFFICIENT_STOCK', '')).reason).toBe('stock');
    expect(errorResult(new ApiError(422, 'PAYMENT_FAILED', '')).reason).toBe('payment');
    const unknown = errorResult(new ApiError(502, 'UPSTREAM_ERROR', ''));
    expect(unknown.reason).toBe('unknown');
    expect(unknown.retry).toBe(true);
    expect(errorResult(new TypeError('Failed to fetch')).reason).toBe('unknown');   // réseau coupé
    expect(errorResult(new ApiError(400, 'BAD_REQUEST', 'x')).reason).toBe('other');
  });
});
