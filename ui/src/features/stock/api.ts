import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError, http } from '../../api/http';

export type StockSummary = { product_id: number; total_quantity: number };

export type WarehouseName = { id: number; name: string };

export type WarehouseFill = WarehouseName & { capacity_units: number; used_units: number; fill_rate: number; status: 'normal' | 'near_full' };

export const NEAR_FULL_RATE = 0.9;

export type StockItem = { product_id: number; warehouse_id: number; warehouse_name: string; quantity: number; updated_at: string };
export type StockDetail = StockSummary & { by_warehouse: StockItem[] };

export function useStockTotals(productIds: number[]) {
  const ids = [...new Set(productIds)].sort((a, b) => a - b);
  const query = useQuery({
    queryKey: ['stock', 'batch', ids],
    enabled: ids.length > 0,
    queryFn: () => http<StockSummary[]>(`/v1/stock?product_ids=${ids.join(',')}`),
    placeholderData: keepPreviousData,
  });
  const totals = new Map<number, number | null>();
  if (query.data) {
    for (const id of ids) totals.set(id, null);
    for (const s of query.data) totals.set(s.product_id, s.total_quantity);
  }
  return { totals, isPending: ids.length > 0 && query.isPending, error: query.error };
}

export function useLowStock(threshold: number, limit: number) {
  return useQuery({
    queryKey: ['stock', 'low', threshold, limit],
    queryFn: () => http<StockSummary[]>(`/v1/stock/low?threshold=${threshold}&limit=${limit}`),
    refetchInterval: 30_000,
  });
}

export function useWarehouseNames(enabled: boolean) {
  return useQuery({
    queryKey: ['warehouses', 'names'],
    enabled,
    queryFn: () => http<WarehouseName[]>('/v1/warehouses/names'),
    staleTime: 5 * 60_000,
  });
}

export function useProductStock(productId: number | null) {
  return useQuery({
    queryKey: ['stock', 'detail', productId],
    enabled: productId !== null,
    queryFn: async () => {
      try {
        return await http<StockDetail>(`/v1/stock/${productId}`);
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return null;
        throw e;
      }
    },
  });
}

export function useUpdateStock() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ productId, warehouseId, quantity }: { productId: number; warehouseId: number; quantity: number }) =>
      http<StockItem>(`/v1/stock/${productId}/warehouses/${warehouseId}`, {
        method: 'PUT',
        body: JSON.stringify({ quantity }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['stock'] });
      qc.invalidateQueries({ queryKey: ['logistics'] });
    },
  });
}

export function useWarehouseFill(enabled: boolean) {
  return useQuery({
    queryKey: ['stock', 'warehouses'],
    enabled,
    queryFn: () => http<WarehouseFill[]>('/v1/warehouses'),
  });
}

export function useCreateStock() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ productId, warehouseId, quantity }: { productId: number; warehouseId: number; quantity: number }) =>
      http<StockItem>('/v1/stock', {
        method: 'POST',
        body: JSON.stringify({ product_id: productId, warehouse_id: warehouseId, quantity }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['stock'] });
      qc.invalidateQueries({ queryKey: ['logistics'] });
    },
  });
}
