import { formatDateTime } from '../../lib/format';
import { Button, Notice } from '../../ui/ui';
import { useKpiDetail, type DashboardSummary, type KpiDetail, type KpiName } from './api';
import { cumulative, DEFINITIONS, endOnLiveValue, formatKpi, hourlyBasket, type BasketHour, type CardId } from './kpis';

type Hour = KpiDetail['hours'][number];

/** Section du bas de page qui liste les produits en rupture (OverviewPage, LowStock). */
export const LOW_STOCK_ID = 'stocks-bas';

/**
 * Panneau ouvert au clic sur une carte : ce que mesure le chiffre, puis un graphique adapté à sa nature.
 * - Commandes : barres par heure (on voit les pics d'activité).
 * - Chiffre d'affaires : courbe cumulée depuis minuit, qui finit sur le chiffre de la carte.
 * - Panier moyen : le panier de chaque heure en barres, la moyenne du jour en ligne (une moyenne ne s'additionne pas).
 * - Taux de rupture : un état sans historique ; les produits sont déjà listés en bas de page, on y renvoie.
 * Partout : aujourd'hui en couleur, hier en gris clair.
 * live : les chiffres de la carte (même requête, rafraîchie toutes les 10 s), pour que le panneau finisse dessus.
 */
export function KpiDetailPanel({ card, live, onClose }: { card: CardId; live?: DashboardSummary['today']; onClose: () => void }) {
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
      {card === 'stockout' ? <GoToLowStock /> : <KpiChart card={card} live={live} />}
    </section>
  );
}

function KpiChart({ card, live }: { card: Exclude<CardId, 'stockout'>; live?: DashboardSummary['today'] }) {
  // Le panier de chaque heure se recalcule à partir des sommes de l'heure (CA et commandes payées).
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
        <LineChart
          kpi="revenue_cents"
          hours={endOnLiveValue(cumulative(detail.hours), live?.revenue_cents)}
          label="Chiffre d'affaires depuis minuit"
        />
      ) : (
        <BasketChart hours={hourlyBasket(detail.hours, paid.data!.hours)} average={live?.average_basket_cents ?? null} />
      )}
      {detail.history_as_of && <span className="text-xs text-muted">Historique d'hier calculé le {formatDateTime(detail.history_as_of)}</span>}
    </>
  );
}

/**
 * Heure sous une barre. Hauteur fixe, même quand elle est masquée : sinon les barres des heures sans
 * étiquette descendent plus bas que les autres. Toutes les heures sur écran large, une sur trois en dessous.
 */
function HourLabel({ hour }: { hour: number }) {
  return (
    <span className={`block h-[14px] shrink-0 text-center text-[10.5px] leading-[14px] text-muted tabular-nums ${hour % 3 ? 'invisible md:visible' : ''}`}>
      {hour} h
    </span>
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
            <div className="flex min-h-0 w-full flex-1 items-end justify-center gap-px">
              <div className="w-1/2 max-w-3 rounded-t bg-line" style={{ height: `${((h.yesterday ?? 0) / max) * 100}%` }} />
              <div className="w-1/2 max-w-3 rounded-t bg-accent" style={{ height: `${((h.today ?? 0) / max) * 100}%` }} />
            </div>
            <HourLabel hour={h.hour} />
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
            {last.yesterday !== null && (
              <span className="text-muted">
                {' '}
                (hier à {last.hour + 1 === 24 ? 'minuit' : `${last.hour + 1} h`} : {formatKpi(kpi, last.yesterday)})
              </span>
            )}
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
              <HourLabel hour={h.hour} />
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

/**
 * Panier moyen heure par heure : barres = panier de l'heure (aujourd'hui, hier), ligne = moyenne depuis minuit
 * (le chiffre de la carte). Une heure sans commande payée n'a pas de barre : il n'y a pas de panier à montrer.
 */
function BasketChart({ hours, average }: { hours: BasketHour[]; average: number | null }) {
  const max = Math.max(1, average ?? 0, ...hours.flatMap((h) => [h.today ?? 0, h.yesterday ?? 0])) * 1.1;
  const orders = (n: number | null) => (n ? ` (${n} commande${n > 1 ? 's' : ''})` : '');
  const tip = (h: BasketHour) =>
    `${h.hour} h – aujourd'hui : ${formatKpi('average_basket_cents', h.today)}${orders(h.todayPaid)} · ` +
    `hier : ${formatKpi('average_basket_cents', h.yesterday)}${orders(h.yesterdayPaid)}`;

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <Legend />
        {average !== null && (
          <span className="flex items-center gap-2 text-sm">
            <span aria-hidden="true" className="inline-block w-5 border-t-2 border-dashed border-ink" />
            Moyenne depuis minuit : <strong className="tabular-nums">{formatKpi('average_basket_cents', average)}</strong>
          </span>
        )}
      </div>
      <div role="img" aria-label={describe('average_basket_cents', hours)} className="relative flex h-48 items-end gap-1 overflow-x-auto">
        {average !== null && (
          // Zone des barres (hauteur moins les 18 px des heures) : la ligne y est placée comme une barre.
          <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 top-0 h-[calc(100%-18px)]">
            <div className="absolute inset-x-0 border-t-2 border-dashed border-ink" style={{ bottom: `${(average / max) * 100}%` }} />
          </div>
        )}
        {hours.map((h) => (
          <div key={h.hour} title={tip(h)} className="flex h-full min-w-[18px] flex-1 flex-col items-center justify-end gap-1">
            <div className="flex h-[calc(100%-18px)] w-full items-end justify-center gap-px">
              <div className="w-1/2 max-w-3 rounded-t bg-line" style={{ height: `${((h.yesterday ?? 0) / max) * 100}%` }} />
              <div className="w-1/2 max-w-3 rounded-t bg-accent" style={{ height: `${((h.today ?? 0) / max) * 100}%` }} />
            </div>
            <HourLabel hour={h.hour} />
          </div>
        ))}
      </div>
      <p className="m-0 text-xs text-muted">Survolez une heure pour voir le panier et le nombre de commandes payées.</p>
    </div>
  );
}

/** Taux de rupture : les produits concernés sont déjà dans « Ruptures et stocks bas » ; on y descend au lieu de les répéter. */
function GoToLowStock() {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <p className="m-0 text-sm text-muted">Les produits concernés sont listés dans « Ruptures et stocks bas », en bas de page.</p>
      <Button onClick={() => document.getElementById(LOW_STOCK_ID)?.scrollIntoView({ behavior: 'smooth', block: 'start' })}>
        Voir les produits ↓
      </Button>
    </div>
  );
}
