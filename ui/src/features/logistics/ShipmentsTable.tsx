import { useCallback, useState } from 'react';
import { getRoles } from '../../auth/auth';
import { can, reservedTo } from '../../auth/permissions';
import { Badge, Button, Notice, fieldClass } from '../../ui/ui';
import { Locked } from '../../ui/Locked';
import { OrderPanel } from '../orders/OrderPanel';
import { useWarehouseNames } from '../stock/api';
import {
  NEXT_STATUS,
  SHIPMENTS_PAGE_SIZE,
  useAdvanceShipment,
  useShipmentCount,
  useShipments,
  type ShipmentFilter,
  type ShipmentStatus,
} from './api';

const STATUS: Record<ShipmentStatus, { label: string; tone: 'neutral' | 'info' | 'ok' }> = {
  preparing: { label: 'En préparation', tone: 'neutral' },
  shipped: { label: 'Expédiée', tone: 'info' },
  delivered: { label: 'Livrée', tone: 'ok' },
};

const ACTION: Partial<Record<ShipmentStatus, string>> = { preparing: 'Marquer expédiée', shipped: 'Marquer livrée' };

const DATE_TIME = new Intl.DateTimeFormat('fr-FR', { dateStyle: 'short', timeStyle: 'short' });
const when = (iso: string | null) => (iso ? DATE_TIME.format(new Date(iso)) : '—');

/** Cartes du haut, comme l'onglet Commandes : ce qu'il reste à faire, puis ce qui est terminé. Un clic filtre la liste. */
const CARDS: { status: ShipmentStatus; label: string; hint: string; dot: string }[] = [
  { status: 'preparing', label: 'À expédier', hint: 'en préparation : à remettre au transporteur', dot: 'bg-muted' },
  { status: 'shipped', label: 'En route', hint: 'chez le transporteur : à marquer livrées', dot: 'bg-info' },
  { status: 'delivered', label: 'Livrées', hint: 'terminées', dot: 'bg-ok' },
];

/**
 * Expéditions (GET /shipments, les plus récentes d'abord), avec l'avancement du statut. Comptes, liste et filtres
 * viennent tous du service Stock : ils sont toujours d'accord. Un clic sur une ligne ouvre la commande (articles à
 * préparer, client, étapes). Sans le droit shipments.update (analyst), les boutons restent visibles mais grisés (D9).
 */
export function ShipmentsTable() {
  const canAdvance = can(getRoles(), 'shipments.update');
  const [filter, setFilter] = useState<ShipmentFilter>({ warehouseId: null, status: null });
  const { warehouseId, status } = filter;
  const [orderId, setOrderId] = useState<number | null>(null);
  const closeOrder = useCallback(() => setOrderId(null), []);
  // Un nouveau filtre repart de la première page.
  const filterKey = `${warehouseId}|${status}`;
  const [paging, setPaging] = useState({ key: filterKey, page: 0 });
  const page = paging.key === filterKey ? paging.page : 0;
  const setPage = (update: (p: number) => number) => setPaging({ key: filterKey, page: update(page) });

  const shipments = useShipments(filter, page);
  const names = useWarehouseNames(true);
  const nameOf = new Map(names.data?.map((w) => [w.id, w.name]));
  const advance = useAdvanceShipment();

  const total = shipments.data?.total ?? 0;
  const pageCount = Math.max(1, Math.ceil(total / SHIPMENTS_PAGE_SIZE));
  const items = shipments.data?.items ?? [];

  return (
    <section id="expeditions" className="flex flex-col gap-4 rounded-[22px] border border-line bg-surface p-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex flex-col">
          <h2 className="m-0 text-[17px] font-bold">Expéditions</h2>
          <span className="text-xs text-muted">
            {shipments.data ? `${total.toLocaleString('fr-FR')} expédition${total > 1 ? 's' : ''}` : ' '}
            {status && (
              <>
                {' · '}
                <button type="button" className="cursor-pointer font-semibold text-accent underline" onClick={() => setFilter({ ...filter, status: null })}>
                  voir toutes
                </button>
              </>
            )}
          </span>
        </div>
        <div className="flex flex-wrap gap-2">
          <label className="flex min-w-[180px] flex-col gap-1 text-xs font-semibold text-muted">
            Entrepôt
            <select
              className={fieldClass}
              value={warehouseId ?? ''}
              onChange={(e) => setFilter({ ...filter, warehouseId: e.target.value ? Number(e.target.value) : null })}
            >
              <option value="">Tous</option>
              {names.data?.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
            </select>
          </label>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        {CARDS.map((c) => (
          <StatusCard
            key={c.status}
            {...c}
            warehouseId={warehouseId}
            active={status === c.status}
            onClick={() => setFilter({ ...filter, status: status === c.status ? null : c.status })}
          />
        ))}
      </div>

      {shipments.error && <Notice tone="bad">{shipments.error.message}</Notice>}
      {advance.error && <Notice tone="bad">{advance.error.message}</Notice>}

      <div className="overflow-x-auto rounded-2xl border border-line">
        <table className="w-full min-w-[760px] border-collapse text-sm">
          <thead>
            <tr className="bg-surface-2 text-left text-xs text-muted">
              <th className="px-4 py-2.5 font-semibold">Expédition</th>
              <th className="px-4 py-2.5 font-semibold">Commande</th>
              <th className="px-4 py-2.5 font-semibold">Entrepôt</th>
              <th className="px-4 py-2.5 font-semibold">Statut</th>
              <th className="px-4 py-2.5 font-semibold">Créée</th>
              <th className="px-4 py-2.5 font-semibold">Expédiée</th>
              <th className="px-4 py-2.5 font-semibold">Livrée</th>
              <th className="px-4 py-2.5 font-semibold">Action</th>
            </tr>
          </thead>
          <tbody>
            {shipments.isPending ? (
              <tr>
                <td colSpan={8} className="px-4 py-4 text-muted">
                  Chargement…
                </td>
              </tr>
            ) : items.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-4 py-4 text-muted">
                  Aucune expédition ne correspond.
                </td>
              </tr>
            ) : (
              items.map((s) => {
                const next = NEXT_STATUS[s.status];
                const busy = advance.isPending && advance.variables?.id === s.id;
                return (
                  <tr key={s.id} onClick={() => setOrderId(s.order_id)} className="cursor-pointer border-t border-line hover:bg-surface-2">
                    <td className="px-4 py-2.5 font-semibold">#{s.id}</td>
                    <td className="px-4 py-2.5">
                      <button
                        type="button"
                        className="cursor-pointer font-semibold text-accent underline"
                        onClick={(e) => {
                          e.stopPropagation();
                          setOrderId(s.order_id);
                        }}
                      >
                        #{s.order_id}
                      </button>
                    </td>
                    <td className="px-4 py-2.5">{nameOf.get(s.warehouse_id) ?? `#${s.warehouse_id}`}</td>
                    <td className="px-4 py-2.5">
                      <Badge tone={STATUS[s.status].tone}>{STATUS[s.status].label}</Badge>
                    </td>
                    <td className="px-4 py-2.5 text-muted">{when(s.created_at)}</td>
                    <td className="px-4 py-2.5 text-muted">{when(s.shipped_at)}</td>
                    <td className="px-4 py-2.5 text-muted">{when(s.delivered_at)}</td>
                    <td className="px-4 py-2">
                      {next ? (
                        <Locked locked={!canAdvance} reason={reservedTo('shipments.update')}>
                          <Button
                            className="min-h-9 whitespace-nowrap px-3 text-sm"
                            disabled={!canAdvance || busy}
                            onClick={(e) => {
                              e.stopPropagation();
                              advance.mutate({ id: s.id, status: next });
                            }}
                          >
                            {busy ? '…' : ACTION[s.status]}
                          </Button>
                        </Locked>
                      ) : (
                        <span className="text-xs text-muted">Terminée</span>
                      )}
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {pageCount > 1 && (
        <nav aria-label="Pagination des expéditions" className="flex flex-wrap items-center justify-center gap-3">
          <Button disabled={page === 0} onClick={() => setPage((p) => p - 1)}>
            ← Précédent
          </Button>
          <span className="min-w-[110px] text-center text-sm font-semibold text-muted">
            Page {page + 1} / {pageCount}
          </span>
          <Button disabled={page + 1 >= pageCount} onClick={() => setPage((p) => p + 1)}>
            Suivant →
          </Button>
        </nav>
      )}
      {orderId !== null && <OrderPanel id={orderId} onClose={closeOrder} />}
    </section>
  );
}

function StatusCard({
  status,
  label,
  hint,
  dot,
  warehouseId,
  active,
  onClick,
}: (typeof CARDS)[number] & { warehouseId: number | null; active: boolean; onClick: () => void }) {
  const count = useShipmentCount(status, warehouseId);
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={`flex cursor-pointer flex-col gap-1.5 rounded-[22px] border p-4 text-left font-[inherit] text-ink transition-colors ${
        active ? 'border-accent bg-surface-2' : 'border-line bg-surface hover:bg-surface-2'
      }`}
    >
      <span className="flex items-center gap-2 text-sm font-semibold text-muted">
        <span aria-hidden="true" className={`size-2.5 rounded-full ${dot}`} />
        {label}
      </span>
      <span className="text-[32px] leading-none font-extrabold tabular-nums">{count.data?.toLocaleString('fr-FR') ?? '…'}</span>
      <span className="text-xs text-muted">{hint}</span>
    </button>
  );
}