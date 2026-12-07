import { useActiveProductCount, useProductsByIds } from '../catalog/api';
import { useLowStock } from '../stock/api';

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
