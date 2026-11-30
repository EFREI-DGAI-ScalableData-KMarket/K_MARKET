import { useState } from 'react';
import { Link, useParams } from 'react-router';
import { ApiError } from '../../api/http';
import { SHOP_ORDERS } from '../../app/paths';
import { formatCents, formatDateTime } from '../../lib/format';
import { Button, Notice } from '../../ui/ui';
import { ORDERS_PAGE_SIZE, useMyOrders, useOrder } from '../orders/api';
import { StatusBadge, StatusSteps } from '../orders/parts';

/** Liste des commandes du client connecté, les plus récentes d'abord. */
export function MyOrdersPage() {
  const [page, setPage] = useState(0);
  const orders = useMyOrders(page);
  const total = orders.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / ORDERS_PAGE_SIZE));

  return (
    <section className="flex flex-col gap-5">
      <h1 className="m-0 text-[28px] font-extrabold tracking-tight">Mes commandes</h1>
      {orders.error && <Notice tone="bad">{orders.error.message}</Notice>}
      {orders.isSuccess && total === 0 && (
        <div className="flex flex-col items-start gap-2">
          <p className="m-0 text-muted">Vous n'avez pas encore passé de commande.</p>
          <Link to="/">← Découvrir la boutique</Link>
        </div>
      )}

      <ul className="m-0 flex list-none flex-col gap-3 p-0">
        {orders.data?.items.map((o) => (
          <li key={o.id}>
            <Link
              to={`${SHOP_ORDERS}/${o.id}`}
              className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-[22px] border border-line bg-surface p-4 text-ink no-underline transition-colors hover:bg-surface-2"
            >
              <span className="font-bold">Commande n° {o.id}</span>
              <span className="text-sm text-muted">{formatDateTime(o.created_at)}</span>
              <span className="ml-auto flex items-center gap-3">
                <StatusBadge status={o.status} />
                <span className="w-[90px] text-right font-extrabold tabular-nums">{formatCents(o.total_cents)}</span>
              </span>
            </Link>
          </li>
        ))}
      </ul>

      {pages > 1 && (
        <nav aria-label="Pages" className="flex items-center gap-3">
          <Button onClick={() => setPage((p) => p - 1)} disabled={page === 0}>
            ← Précédentes
          </Button>
          <span className="text-sm text-muted">
            Page {page + 1} / {pages}
          </span>
          <Button onClick={() => setPage((p) => p + 1)} disabled={page + 1 >= pages}>
            Suivantes →
          </Button>
        </nav>
      )}
    </section>
  );
}

/**
 * Détail d'une commande du client : avancement, articles (nom et prix figés à la commande), total.
 * La commande d'un autre client répond 404 (le service ne révèle pas qu'elle existe).
 */
export function MyOrderPage() {
  const id = Number(useParams().id);
  const order = useOrder(id);

  if (!Number.isInteger(id) || (order.error instanceof ApiError && order.error.status === 404)) {
    return (
      <section className="flex flex-col items-start gap-3">
        <h1 className="m-0 text-[28px] font-extrabold">Commande introuvable</h1>
        <Link to={SHOP_ORDERS}>← Mes commandes</Link>
      </section>
    );
  }

  return (
    <section className="flex max-w-2xl flex-col gap-5">
      <Link to={SHOP_ORDERS}>← Mes commandes</Link>
      {order.error && <Notice tone="bad">{order.error.message}</Notice>}
      {order.data && (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="m-0 text-[28px] font-extrabold tracking-tight">Commande n° {order.data.id}</h1>
            <StatusBadge status={order.data.status} />
          </div>
          <p className="m-0 text-sm text-muted">Passée le {formatDateTime(order.data.created_at)}</p>

          <StatusSteps status={order.data.status} />

          <ul className="m-0 flex list-none flex-col divide-y divide-line rounded-[22px] border border-line bg-surface p-0">
            {order.data.items.map((item) => (
              <li key={item.product_id} className="flex items-center gap-4 px-4 py-3">
                <Link to={`/produit/${item.product_id}`} className="min-w-0 flex-1 truncate font-semibold text-ink no-underline hover:underline">
                  {item.product_name}
                </Link>
                <span className="text-sm text-muted tabular-nums">
                  {item.quantity} × {formatCents(item.unit_price_cents)}
                </span>
                <span className="w-[90px] text-right font-bold tabular-nums">{formatCents(item.line_total_cents)}</span>
              </li>
            ))}
          </ul>

          <div className="flex items-baseline justify-end gap-3">
            <span className="text-muted">Total</span>
            <span className="text-[26px] font-extrabold tabular-nums">{formatCents(order.data.total_cents)}</span>
          </div>
        </>
      )}
    </section>
  );
}
