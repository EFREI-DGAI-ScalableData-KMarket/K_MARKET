import { useState } from 'react';
import { useProductsByIds } from '../catalog/api';
import { useDashboardSummary } from '../overview/api';
import { StockAlertItem } from '../overview/StockAlertItem';
import { useOutOfStock } from '../overview/stockout';
import { Badge, Notice } from '../../ui/ui';
import { ProductStockPanel } from './ProductStockPanel';

/**
 * « Un produit va-t-il manquer ? » (besoin du rôle logistics dans le sujet) :
 * - ruptures proches, levées par le job temps réel (mêmes alertes que la Vue d'ensemble) ;
 * - produits en vente déjà à 0, tous entrepôts (services Stock et Catalogue).
 * Un clic ouvre le stock du produit pour le réapprovisionner.
 */
export function StockRisks() {
  const summary = useDashboardSummary();
  const outOfStock = useOutOfStock();
  const alerts = summary.data?.stock_alerts ?? [];
  const alerted = new Set(alerts.map((a) => a.product_id));
  const products = useProductsByIds(alerts.map((a) => a.product_id));
  const byId = new Map(products.data?.map((p) => [p.product_id, p]));
  const empty = outOfStock.out.filter((p) => !alerted.has(p.product_id));
  const [open, setOpen] = useState<{ id: number; name: string } | null>(null);

  const count = alerts.length + empty.length;
  const error = summary.error ?? outOfStock.error;

  return (
    <section aria-live="polite" className="flex flex-col gap-3 rounded-[22px] border border-line bg-surface p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="m-0 text-[17px] font-bold">Ruptures de stock</h2>
        <span className={`text-sm font-semibold ${count ? 'text-bad' : 'text-muted'}`}>
          {alerts.length} proche{alerts.length > 1 ? 's' : ''} · {empty.length} en rupture
        </span>
      </div>
      <p className="m-0 text-xs text-muted">
        Rupture proche : au rythme des ventes des 5 dernières minutes, le stock tiendra moins de 30 min (calcul en direct).
        Cliquez un produit pour le réapprovisionner.
      </p>

      {error && <Notice tone="bad">{error.message}</Notice>}
      {!summary.data || outOfStock.loading ? (
        <p className="m-0 text-muted">Chargement…</p>
      ) : count === 0 ? (
        <p className="m-0 text-sm text-muted">Aucun produit en rupture ni sur le point de l'être.</p>
      ) : (
        <ul className="m-0 grid max-h-[340px] list-none grid-cols-1 gap-2 overflow-y-auto p-0 lg:grid-cols-2">
          {/* En rupture d'abord : le cas le plus grave. */}
          {empty.map((p) => (
            <li key={`z${p.product_id}`}>
              <button
                type="button"
                onClick={() => setOpen({ id: p.product_id, name: p.name })}
                className="flex w-full cursor-pointer items-center gap-3 rounded-2xl bg-bad-bg px-4 py-3 text-left font-[inherit] text-ink hover:ring-2 hover:ring-bad hover:ring-inset"
              >
                {p.image_url && <img src={p.image_url} alt="" className="size-10 shrink-0 rounded-lg object-cover" />}
                <div className="flex min-w-0 flex-1 flex-col">
                  <span className="truncate font-semibold">{p.name}</span>
                  <span className="text-xs text-muted">En rupture · plus aucune unité dans les entrepôts</span>
                </div>
                <Badge tone="bad">Rupture</Badge>
              </button>
            </li>
          ))}
          {alerts.map((a) => {
            const p = byId.get(a.product_id);
            return (
              <StockAlertItem
                key={`a${a.product_id}`}
                alert={a}
                product={p}
                onClick={() => setOpen({ id: a.product_id, name: p?.name ?? `Produit #${a.product_id}` })}
              />
            );
          })}
        </ul>
      )}
      {open && <ProductStockPanel productId={open.id} name={open.name} onClose={() => setOpen(null)} />}
    </section>
  );
}
