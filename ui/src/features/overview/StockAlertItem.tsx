import { formatRelative } from '../../lib/format';
import { Badge } from '../../ui/ui';
import type { ProductSummary } from '../catalog/api';
import type { DashboardSummary } from './api';

export type StockAlert = DashboardSummary['stock_alerts'][number];

const plural = (n: number, word: string) => `${n.toLocaleString('fr-FR')} ${word}${n > 1 ? 's' : ''}`;

/**
 * Une rupture proche levée par le job temps réel : le stock tiendrait moins de 30 min au rythme de vente des
 * 5 dernières minutes. Vue d'ensemble et Logistique ; onClick (facultatif) rend la ligne cliquable.
 * Le contour de survol est dessiné à l'intérieur (ring-inset) : la liste qui contient la ligne défile
 * (overflow-y-auto) et couperait un contour dessiné à l'extérieur.
 */
export function StockAlertItem({ alert: a, product: p, onClick }: { alert: StockAlert; product?: ProductSummary; onClick?: () => void }) {
  const body = (
    <>
      {p?.image_url && <img src={p.image_url} alt="" className="size-10 shrink-0 rounded-lg object-cover" />}
      <div className="flex min-w-0 flex-1 flex-col">
        <span className="truncate font-semibold">{p?.name ?? `Produit #${a.product_id}`}</span>
        <span className="text-xs text-muted">
          Rupture proche · {plural(a.remaining_units, 'unité')} · {a.units_per_minute.toLocaleString('fr-FR')} vendues/min · depuis{' '}
          {formatRelative(a.raised_at).replace('il y a ', '')}
        </span>
      </div>
      <Badge tone="bad">{a.remaining_units === 0 ? 'Rupture' : `≈ ${Math.max(1, Math.round(a.minutes_left))} min`}</Badge>
    </>
  );
  const cls = 'flex w-full items-center gap-3 rounded-2xl bg-bad-bg px-4 py-3 text-left';
  return (
    <li>
      {onClick ? (
        <button type="button" onClick={onClick} className={`${cls} cursor-pointer font-[inherit] text-ink hover:ring-2 hover:ring-bad hover:ring-inset`}>
          {body}
        </button>
      ) : (
        <div className={cls}>{body}</div>
      )}
    </li>
  );
}
