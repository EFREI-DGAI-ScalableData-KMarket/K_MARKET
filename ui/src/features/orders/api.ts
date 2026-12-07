import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { http } from '../../api/http';

export const ORDER_STATUSES = [
  'pending',
  'stock_reserved',
  'paid',
  'preparing',
  'shipped',
  'delivered',
  'payment_failed',
  'rejected',
  'cancelled',
] as const;
export type OrderStatus = (typeof ORDER_STATUSES)[number];

export type Order = {
  id: number;
  customer_id: number;
  status: OrderStatus;
  total_cents: number;
  created_at: string;
  updated_at: string;
  customer?: { id: number; name: string };
};

export type OrderDetail = Omit<Order, 'customer'> & {
  customer: { id: number; name: string; email: string } | null;
  items: { product_id: number; product_name: string; quantity: number; unit_price_cents: number; line_total_cents: number }[];
};

export const ORDERS_PAGE_SIZE = 20;

export function useOrders(filter: { status: OrderStatus | null; customerId: number | null }, page: number) {
  const params = new URLSearchParams({ limit: String(ORDERS_PAGE_SIZE), offset: String(page * ORDERS_PAGE_SIZE) });
  if (filter.status) params.set('status', filter.status);
  if (filter.customerId !== null) params.set('customer_id', String(filter.customerId));
  return useQuery({
    queryKey: ['orders', 'list', filter, page],
    queryFn: () => http<{ items: Order[]; total: number }>(`/v1/orders?${params}`),
    placeholderData: keepPreviousData,
    refetchInterval: 15_000,
  });
}

export function useOrderCount(status: OrderStatus | null) {
  const params = new URLSearchParams({ limit: '1' });
  if (status) params.set('status', status);
  return useQuery({
    queryKey: ['orders', 'count', status],
    queryFn: () => http<{ total: number }>(`/v1/orders?${params}`).then((d) => d.total),
    refetchInterval: 30_000,
  });
}

export function useMyOrders(page: number) {
  const params = new URLSearchParams({ limit: String(ORDERS_PAGE_SIZE), offset: String(page * ORDERS_PAGE_SIZE) });
  return useQuery({
    queryKey: ['orders', 'mine', page],
    queryFn: () => http<{ items: Order[]; total: number }>(`/v1/orders?${params}`),
    placeholderData: keepPreviousData,
    refetchInterval: 30_000, // le statut avance côté logistique (préparation, expédition, livraison)
  });
}

const IN_PROGRESS: readonly OrderStatus[] = ['paid', 'preparing', 'shipped'];

export function useOrder(id: number) {
  return useQuery({
    queryKey: ['orders', 'detail', id],
    queryFn: () => http<OrderDetail>(`/v1/orders/${id}`),
    retry: false, // 404 = commande inconnue, inutile de réessayer
    refetchInterval: (query) => (query.state.data && IN_PROGRESS.includes(query.state.data.status) ? 30_000 : false),
  });
}

export function useUpdateOrderStatus() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, status }: { id: number; status: OrderStatus }) =>
      http<Order>(`/v1/orders/${id}/status`, { method: 'PATCH', body: JSON.stringify({ status }) }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['orders'] });
      qc.invalidateQueries({ queryKey: ['logistics', 'shipments'] });
    },
  });
}