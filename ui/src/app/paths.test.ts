import { describe, expect, it } from 'vitest';
import { safeShopNext } from './paths';

describe('safeShopNext', () => {
  it('garde un chemin de la boutique', () => {
    expect(safeShopNext('/panier')).toBe('/panier');
    expect(safeShopNext('/produit/12?x=1')).toBe('/produit/12?x=1');
  });

  it("renvoie à l'accueil sans paramètre", () => {
    expect(safeShopNext(null)).toBe('/');
    expect(safeShopNext('')).toBe('/');
  });

  it('refuse une redirection vers un autre site', () => {
    expect(safeShopNext('//evil.example')).toBe('/');
    expect(safeShopNext('https://evil.example')).toBe('/');
  });

  it("refuse l'espace de gestion", () => {
    expect(safeShopNext('/gestion')).toBe('/');
    expect(safeShopNext('/gestion/commandes')).toBe('/');
  });
});
