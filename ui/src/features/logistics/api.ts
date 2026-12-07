import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { http } from '../../api/http';

export type ShipmentStatus = 'preparing' | 'shipped' | 'delivered';

export type Shipment = {
  id: number;
  order_id: number;
  warehouse_id: number;
  status: ShipmentStatus;
  created_at: string;
  shipped_at: string | null;
  delivered_at: string | null;
};

/**
 * GET /v1/dashboard/logistics (contrat dashboard.openapi.yaml, schéma LogisticsSummary) : état courant du job Spark
 * temps réel, historique sur 24 h calculé par Spark dans le lake.
 */
export type LogisticsSummary = {
  /** no_data : ni le flux temps réel ni le lake n'ont encore de remplissage */
  status: 'ok' | 'no_data';
  /** Source des cartes d'entrepôt : stream (temps réel) ou lake (flux arrêté) */
  fill_source: 'stream' | 'lake' | null;
  /** Dernière écriture du flux temps réel */
  live_as_of: string | null;
  /** Fin du dernier calcul dans le lake (courbes) */
  data_as_of: string | null;
  near_full_threshold: number;
  warehouses: Warehouse[];
  /** 24 dernières heures, par entrepôt puis par heure croissante */
  history: { warehouse_id: number; hour: string; fill_rate: number }[];
};

export type Warehouse = {
  warehouse_id: number;
  name: string;
  used_units: number;
  capacity_units: number;
  /** used_units / capacity_units, de 0 à 1 */
  fill_rate: number;
  status: 'normal' | 'near_full';
  /** Dernier mouvement de stock pris en compte */
  measured_at: string | null;
};

export function useLogistics() {
  return useQuery({
    queryKey: ['logistics', 'summary'],
    queryFn: () => http<LogisticsSummary>('/v1/dashboard/logistics'),
    refetchInterval: 10_000, // comme la vue d'ensemble : les cartes suivent le flux (le lake est en cache 30 s côté service)
  });
}

/** Filtre du tableau des expéditions (entrepôt choisi, carte de statut cliquée). */
export type ShipmentFilter = { warehouseId: number | null; status: ShipmentStatus | null };

export const SHIPMENTS_PAGE_SIZE = 20;

export function useShipments(filter: ShipmentFilter, page: number) {
  const params = new URLSearchParams({ limit: String(SHIPMENTS_PAGE_SIZE), offset: String(page * SHIPMENTS_PAGE_SIZE) });
  if (filter.warehouseId !== null) params.set('warehouse_id', String(filter.warehouseId));
  if (filter.status) params.set('status', filter.status);
  return useQuery({
    queryKey: ['logistics', 'shipments', filter, page],
    queryFn: () => http<{ items: Shipment[]; total: number }>(`/v1/shipments?${params}`),
    placeholderData: keepPreviousData,
    refetchInterval: 15_000,
  });
}

/** Nombre d'expéditions d'un statut (toutes si null), pour l'entrepôt choisi : le total de la liste filtrée. */
export function useShipmentCount(status: ShipmentStatus | null, warehouseId: number | null) {
  const params = new URLSearchParams({ limit: '1' });
  if (status) params.set('status', status);
  if (warehouseId !== null) params.set('warehouse_id', String(warehouseId));
  return useQuery({
    queryKey: ['logistics', 'shipments', 'count', status, warehouseId],
    queryFn: () => http<{ total: number }>(`/v1/shipments?${params}`).then((d) => d.total),
    refetchInterval: 15_000,
  });
}

/** Étape suivante d'une expédition (pas de retour arrière : le service renvoie 409 sinon). */
export const NEXT_STATUS: Partial<Record<ShipmentStatus, ShipmentStatus>> = { preparing: 'shipped', shipped: 'delivered' };

/** Fait avancer une expédition (rôles admin, logistics) ; émet inventory.shipment-status-changed. */
export function useAdvanceShipment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, status }: { id: number; status: ShipmentStatus }) =>
      http<Shipment>(`/v1/shipments/${id}/status`, { method: 'PATCH', body: JSON.stringify({ status }) }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['logistics', 'shipments'] });
      // La commande suit son expédition via Kafka (orders-service consomme inventory.shipment-status-changed) :
      // on relit les commandes un peu après, le temps que l'événement passe.
      setTimeout(() => qc.invalidateQueries({ queryKey: ['orders'] }), 2_000);
    },
  });
}