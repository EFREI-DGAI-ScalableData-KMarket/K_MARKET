import { useActiveProductCount, useProductsByIds } from '../catalog/api';
import { useLowStock } from '../stock/api';

/**
 * Produits en vente (actifs au catalogue) dont le stock total, tous entrepôts, vaut 0 : la carte « Taux de rupture »
 * et la liste de son panneau. Les archivés sont exclus des deux côtés : ils ne sont plus en vente.
 * Un produit actif sans aucune ligne de stock n'est pas compté : /stock/low ne connaît que les lignes existantes.
 */
export function useOutOfStock() {
  const active = useActiveProductCount();
  const zero = useLowStock(0, 200);
  const zeroIds = zero.data?.map((s) => s.product_id) ?? [];
  const products = useProductsByIds(zeroIds);
  const out = (products.data ?? []).filter((p) => p.status === 'active');

  return {
    activeCount: active.data,
    out,
    error: active.error ?? zero.error ?? products.error,
    loading: active.isPending || zero.isPending || (zeroIds.length > 0 && products.isPending),
  };
}
