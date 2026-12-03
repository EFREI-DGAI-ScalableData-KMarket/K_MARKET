import { formatDateTime } from '../../lib/format';
import { CATEGORY_LABELS } from '../catalog/categories';
import { Button, Notice } from '../../ui/ui';
import { useKpiDetail, type KpiDetail, type KpiName } from './api';
import { cumulative, cumulativeBasket, DEFINITIONS, formatKpi, type CardId } from './kpis';
import { useOutOfStock } from './stockout';

type Hour = KpiDetail['hours'][number];

/**
 * Panneau ouvert au clic sur une carte : ce que mesure le chiffre, puis un graphique adapté à sa nature.
 * - Commandes : barres par heure (on voit les pics d'activité).
 * - Chiffre d'affaires : courbe cumulée depuis minuit (le dernier point est le chiffre de la carte).
 * - Panier moyen : courbe de la moyenne depuis minuit (une moyenne ne s'additionne pas : pas de barres).
 * - Taux de rupture : un état sans historique, donc la liste des produits concernés.
 * Partout : aujourd'hui en couleur, hier en gris clair.
 */
export function KpiDetailPanel({ card, onClose }: { card: CardId; onClose: () => void }) {
  const def = DEFINITIONS[card];

  return (
    <section id="kpi-detail" aria-label={`Détail : ${def.title}`} className="flex flex-col gap-4 rounded-[22px] border border-line bg-surface p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="flex flex-col gap-1">
          <h2 className="m-0 text-[17px] font-bold">{def.title}</h2>
          <p className="m-0 max-w-3xl text-sm">{def.definition}</p>
          <p className="m-0 max-w-3xl text-xs text-muted">{def.source}</p>
        </div>
        <Button onClick={onClose} aria-label="Fermer le détail">
          Fermer
        </Button>
      </div>
      {card === 'stockout' ? <OutOfStockList /> : <KpiChart card={card} />}
    </section>
  );
}

function KpiChart({ card }: { card: Exclude<CardId, 'stockout'> }) {
  // Le panier moyen se recalcule à partir des sommes (CA et commandes payées), jamais des paniers horaires.
  const main = useKpiDetail(card === 'average_basket_cents' ? 'revenue_cents' : card);
  const paid = useKpiDetail(card === 'average_basket_cents' ? 'orders_paid' : null);

  const error = main.error ?? paid.error;
  if (error) return <Notice tone="bad">{error.message}</Notice>;
  if (!main.data || (card === 'average_basket_cents' && !paid.data)) return <p className="m-0 text-muted">Chargement…</p>;

  const detail = main.data;
  return (
    <>
      {detail.history_status === 'no_history' && (
        <Notice tone="neutral">Hier n'est pas encore disponible dans le data lake : seule la journée en cours est affichée.</Notice>
      )}
      {card === 'orders' ? (
        <HoursChart kpi="orders" hours={detail.hours} />
      ) : card === 'revenue_cents' ? (
        <LineChart kpi="revenue_cents" hours={cumulative(detail.hours)} label="Chiffre d'affaires cumulé depuis minuit" />
      ) : (
        <LineChart kpi="average_basket_cents" hours={cumulativeBasket(detail.hours, paid.data!.hours)} label="Panier moyen depuis minuit" />
      )}
      {detail.history_as_of && <span className="text-xs text-muted">Historique d'hier calculé le {formatDateTime(detail.history_as_of)}</span>}
    </>
  );
}

function Legend() {
  return (
    <div className="flex gap-4 text-xs text-muted" aria-hidden="true">
      <span className="flex items-center gap-1.5">
        <span className="inline-block size-3 rounded-sm bg-accent" /> Aujourd'hui
      </span>
      <span className="flex items-center gap-1.5">
        <span className="inline-block size-3 rounded-sm bg-line" /> Hier
      </span>
    </div>
  );
}

const describe = (kpi: KpiName, hours: Hour[]) =>
  hours
    .filter((h) => h.today !== null || h.yesterday !== null)
    .map((h) => `${h.hour} h : aujourd'hui ${formatKpi(kpi, h.today)}, hier ${formatKpi(kpi, h.yesterday)}`)
    .join(' ; ');

/** 24 heures locales : barre pleine = aujourd'hui, barre claire = hier. Une heure à venir n'a pas de barre aujourd'hui. */
function HoursChart({ kpi, hours }: { kpi: KpiName; hours: { hour: number; today: number | null; yesterday: number | null }[] }) {
  const max = Math.max(1, ...hours.flatMap((h) => [h.today ?? 0, h.yesterday ?? 0]));
  const label = describe(kpi, hours);

  return (
    <div className="flex flex-col gap-2">
      <Legend />
      <div role="img" aria-label={label} className="flex h-48 items-end gap-1 overflow-x-auto">
        {hours.map((h) => (
          <div
            key={h.hour}
            title={`${h.hour} h – aujourd'hui : ${formatKpi(kpi, h.today)} · hier : ${formatKpi(kpi, h.yesterday)}`}
            className="flex h-full min-w-[18px] flex-1 flex-col items-center justify-end gap-1"
          >
            <div className="flex h-full w-full items-end justify-center gap-px">
              <div className="w-1/2 max-w-3 rounded-t bg-line" style={{ height: `${((h.yesterday ?? 0) / max) * 100}%` }} />
              <div className="w-1/2 max-w-3 rounded-t bg-accent" style={{ height: `${((h.today ?? 0) / max) * 100}%` }} />
            </div>
            <span className="text-[10.5px] text-muted tabular-nums">{h.hour % 3 === 0 ? `${h.hour} h` : ''}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

const W = 720;
const H = 180;

/**
 * Courbes sur 24 heures locales : aujourd'hui (jusqu'à l'heure en cours, point final marqué) et hier.
 * L'axe vertical part de 0 ; l'info-bulle de chaque heure donne les deux valeurs.
 */
function LineChart({ kpi, hours, label }: { kpi: KpiName; hours: Hour[]; label: string }) {
  const max = Math.max(1, ...hours.flatMap((h) => [h.today ?? 0, h.yesterday ?? 0]));
  const x = (hour: number) => (hour / 23) * W;
  const y = (v: number) => H - (v / max) * (H - 8);
  const line = (pick: (h: Hour) => number | null) =>
    hours.flatMap((h) => (pick(h) === null ? [] : [`${x(h.hour)},${y(pick(h)!)}`])).join(' ');
  const last = [...hours].reverse().find((h) => h.today !== null);

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <Legend />
        {last && last.today !== null && (
          <span className="text-sm">
            {label} : <strong className="tabular-nums">{formatKpi(kpi, last.today)}</strong>
            {last.yesterday !== null && <span className="text-muted"> (hier à la même heure : {formatKpi(kpi, last.yesterday)})</span>}
          </span>
        )}
      </div>
      <div role="img" aria-label={describe(kpi, hours)} className="relative h-48">
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="absolute inset-0 h-[calc(100%-18px)] w-full overflow-visible">
          <line x1={0} x2={W} y1={H} y2={H} className="stroke-line" strokeWidth={1} vectorEffect="non-scaling-stroke" />
          <polyline points={line((h) => h.yesterday)} fill="none" className="stroke-line" strokeWidth={3} vectorEffect="non-scaling-stroke" />
          <polyline points={line((h) => h.today)} fill="none" className="stroke-accent" strokeWidth={3} vectorEffect="non-scaling-stroke" />
        </svg>
        <div className="absolute inset-0 flex">
          {hours.map((h) => (
            <div
              key={h.hour}
              title={`${h.hour} h – aujourd'hui : ${formatKpi(kpi, h.today)} · hier : ${formatKpi(kpi, h.yesterday)}`}
              className="flex h-full min-w-0 flex-1 flex-col justify-end"
            >
              <span className="text-center text-[10.5px] text-muted tabular-nums">{h.hour % 3 === 0 ? `${h.hour} h` : ''}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

/** Taux de rupture : pas d'historique, on montre les produits concernés (en vente, plus aucune unité). */
function OutOfStockList() {
  const { out, error, loading } = useOutOfStock();
  if (error) return <Notice tone="bad">{error.message}</Notice>;
  if (loading) return <p className="m-0 text-muted">Chargement…</p>;
  if (out.length === 0) return <p className="m-0 text-sm text-muted">Aucun produit en vente n'est en rupture.</p>;

  return (
    <ul className="m-0 grid list-none grid-cols-1 gap-2 p-0 sm:grid-cols-2">
      {out.map((p) => (
        <li key={p.product_id} className="flex items-center gap-3 rounded-2xl bg-warn-bg px-4 py-3">
          {p.image_url && <img src={p.image_url} alt="" className="size-10 shrink-0 rounded-lg object-cover" />}
          <div className="flex min-w-0 flex-1 flex-col">
            <span className="truncate font-semibold">{p.name}</span>
            <span className="text-xs text-muted">
              {CATEGORY_LABELS[p.category] ?? p.category} · produit #{p.product_id}
            </span>
          </div>
          <span className="text-sm font-bold text-warn">0 unité</span>
        </li>
      ))}
    </ul>
  );
}
