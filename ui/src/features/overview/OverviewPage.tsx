import { useEffect, useState } from 'react';
import { formatCents, formatRelative, formatSince } from '../../lib/format';
import { Badge, Button, Notice, fieldClass } from '../../ui/ui';
import { useProductsByIds } from '../catalog/api';
import { CATEGORY_LABELS } from '../catalog/categories';
import { useLowStock, useWarehouseNames } from '../stock/api';
import { LOW_STOCK_THRESHOLD, stockLevel } from '../stock/levels';
import { STALE_AFTER_MS, useDashboardSummary, type DashboardSummary } from './api';
import { KpiDetailPanel, LOW_STOCK_ID } from './KpiDetailPanel';
import { StockAlertItem } from './StockAlertItem';
import { comparisonNote, comparisonText, type CardId } from './kpis';
import { useOutOfStock } from './stockout';

const HOUR = new Intl.DateTimeFormat('fr-FR', { hour: '2-digit', timeZone: 'Europe/Paris' }); // « 07 h » (axe du graphique)
const PARIS_HOUR = new Intl.DateTimeFormat('fr-FR', { hour: 'numeric', hourCycle: 'h23', timeZone: 'Europe/Paris' });
/** Heure de Paris en nombre (7), sans le « h » que le format français ajoute déjà (« 07 h »). */
const parisHour = (iso: string) => Number(PARIS_HOUR.formatToParts(new Date(iso)).find((p) => p.type === 'hour')?.value);
const plural = (n: number, word: string) => `${n.toLocaleString('fr-FR')} ${word}${n > 1 ? 's' : ''}`;
const pct = (rate: number) => `${(rate * 100).toLocaleString('fr-FR', { maximumFractionDigits: 1 })} %`;

export function OverviewPage() {
  const today = new Intl.DateTimeFormat('fr-FR', { weekday: 'long', day: 'numeric', month: 'long' }).format(new Date());
  const summary = useDashboardSummary();
  const [open, setOpen] = useState<CardId | null>(null);
  const toggle = (card: CardId) => setOpen((current) => (current === card ? null : card));

  return (
    <section className="flex flex-col gap-5">
      <div className="flex flex-col gap-1">
        <h1 className="m-0 text-[28px] font-extrabold tracking-tight">Aujourd'hui, {today}</h1>
        <Freshness summary={summary.data} />
      </div>
      {summary.error && <Notice tone="bad">{summary.error.message}</Notice>}
      <Kpis today={summary.data?.today} comparison={summary.data?.comparison} open={open} onToggle={toggle} />
      <ComparisonNote comparison={summary.data?.comparison} />
      {open && <KpiDetailPanel card={open} live={summary.data?.today} onClose={() => setOpen(null)} />}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[3fr_2fr]">
        <HourlyChart hourly={summary.data?.hourly} />
        <LiveAlerts summary={summary.data} />
      </div>
      <LowStock />
    </section>
  );
}

/** Heure courante, mise à jour régulièrement : « il y a 3 min » doit vieillir même si les données ne changent pas. */
function useNow(intervalMs: number) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), intervalMs);
    return () => clearInterval(t);
  }, [intervalMs]);
  return now;
}

/**
 * État du flux temps réel. Le signal de vie (toutes les 15 s) dit si le job tourne ; data_as_of dit quand il a
 * traité son dernier événement. Sans achat, le flux reste actif : seul l'arrêt du job déclenche l'avertissement.
 */
function Freshness({ summary }: { summary?: DashboardSummary }) {
  const now = useNow(5000);
  if (!summary) return null;
  const { stream_alive_at: aliveAt, data_as_of: dataAsOf } = summary;
  if (aliveAt === null || now - new Date(aliveAt).getTime() > STALE_AFTER_MS) {
    return (
      <Notice tone="warn">
        Flux temps réel arrêté{aliveAt ? ` : dernier signal ${formatRelative(aliveAt, now)}` : ''}. Les chiffres et les alertes ne
        sont plus à jour.
      </Notice>
    );
  }
  return (
    <span className="text-xs text-muted">
      Flux temps réel actif (Kafka → Spark) ·{' '}
      {dataAsOf ? `dernier événement ${formatRelative(dataAsOf, now)}` : "aucun événement reçu pour l'instant"}
    </span>
  );
}

/**
 * Les 4 chiffres du jour du sujet : 3 viennent du flux temps réel, le taux de rupture des services Catalogue et Stock.
 * Chaque carte s'ouvre au clic (définition, source, heure par heure). Les 3 premières montrent l'écart avec la veille.
 */
function Kpis({
  today,
  comparison,
  open,
  onToggle,
}: {
  today?: DashboardSummary['today'];
  comparison?: DashboardSummary['comparison'];
  open: CardId | null;
  onToggle: (card: CardId) => void;
}) {
  const card = (id: CardId) => ({ selected: open === id, onClick: () => onToggle(id) });
  return (
    <section aria-label="Chiffres du jour" className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <Kpi
        label="Commandes du jour"
        value={today ? today.orders.toLocaleString('fr-FR') : '…'}
        hint={today ? `${plural(today.orders_paid, 'payée')} · ${plural(today.payments_failed, 'paiement refusé')}` : 'Chargement'}
        delta={<Delta comparison={comparison} kpi="orders" />}
        {...card('orders')}
      />
      <Kpi
        label="Chiffre d'affaires"
        value={today ? formatCents(today.revenue_cents) : '…'}
        hint="Commandes payées depuis minuit"
        delta={<Delta comparison={comparison} kpi="revenue_cents" />}
        {...card('revenue_cents')}
      />
      <Kpi
        label="Panier moyen"
        value={!today ? '…' : today.average_basket_cents === null ? '—' : formatCents(today.average_basket_cents)}
        hint="Par commande payée, depuis minuit"
        delta={<Delta comparison={comparison} kpi="average_basket_cents" />}
        {...card('average_basket_cents')}
      />
      <StockoutKpi {...card('stockout')} />
    </section>
  );
}

/** Une seule phrase pour les trois cartes : jusqu'où va la comparaison, et quand l'heure en cours y entrera. */
function ComparisonNote({ comparison }: { comparison?: DashboardSummary['comparison'] }) {
  if (comparison?.status !== 'ok' || !comparison.until) return null;
  return <p className="-mt-2 m-0 text-xs text-muted">{comparisonNote(parisHour(comparison.until))}</p>;
}

const DELTA_TONE = { ok: 'text-ok', bad: 'text-bad', neutral: 'text-muted' } as const;

/**
 * Comparaison avec la veille sur les mêmes heures pleines (docs/kpi-definitions.md, R5) : « +8,1 % vs hier de 0 h à
 * 7 h (hier : 149) », ou la valeur d'hier seule quand un pourcentage n'a pas de sens (hier à 0).
 */
function Delta({ comparison, kpi }: { comparison?: DashboardSummary['comparison']; kpi: 'orders' | 'revenue_cents' | 'average_basket_cents' }) {
  if (!comparison) return null;
  if (comparison.status === 'too_early') return <span className="text-xs text-muted">Comparaison avec hier à partir de 1 h</span>;
  if (comparison.status === 'no_history' || !comparison.kpis || !comparison.until) {
    return <span className="text-xs text-muted">Hier : pas encore dans le data lake</span>;
  }
  const line = comparisonText(kpi, comparison.kpis[kpi], parisHour(comparison.until));
  if (!line) return null;
  return (
    <span className="text-xs">
      {line.delta && <span className={`font-bold ${DELTA_TONE[line.tone]}`}>{line.delta}</span>}
      <span className="text-muted">{line.text}</span>
    </span>
  );
}

/** Commandes heure par heure depuis minuit (heure de Paris) ; les heures sans commande sont affichées à zéro. */
function HourlyChart({ hourly }: { hourly?: DashboardSummary['hourly'] }) {
  const rows = fillHours(hourly ?? []);
  const max = Math.max(1, ...rows.map((h) => h.orders));

  return (
    <section className="flex flex-col gap-4 rounded-[22px] border border-line bg-surface p-5">
      <div className="flex flex-col">
        <h2 className="m-0 text-[17px] font-bold">Commandes par heure</h2>
        <span className="text-xs text-muted">Depuis minuit · calculé par Spark à partir des événements Kafka</span>
      </div>
      {!hourly ? (
        <p className="m-0 text-muted">Chargement…</p>
      ) : rows.length === 0 ? (
        <p className="m-0 text-muted">Pas encore de commande aujourd'hui.</p>
      ) : (
        <div
          role="img"
          aria-label={`Commandes par heure : ${rows.map((h) => `${HOUR.format(new Date(h.hour))} ${h.orders}`).join(', ')}`}
          className="flex h-52 items-end gap-1.5"
        >
          {rows.map((h) => (
            <div
              key={h.hour}
              title={`${HOUR.format(new Date(h.hour))} : ${plural(h.orders, 'commande')} · ${formatCents(h.revenue_cents)}`}
              className="flex h-full min-w-0 flex-1 flex-col items-center justify-end gap-1"
            >
              <span className="text-[11px] font-semibold tabular-nums">{h.orders || ''}</span>
              <div className="w-full max-w-10 rounded-t-lg bg-accent" style={{ height: `${(h.orders / max) * 80}%` }} />
              <span className="text-[11px] text-muted">{HOUR.format(new Date(h.hour))}</span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

/** Complète les heures manquantes entre la première et la dernière heure reçues (une heure sans commande = 0). */
function fillHours(hourly: DashboardSummary['hourly']) {
  if (hourly.length === 0) return [];
  const byHour = new Map(hourly.map((h) => [new Date(h.hour).getTime(), h]));
  const first = new Date(hourly[0].hour).getTime();
  const last = new Date(hourly[hourly.length - 1].hour).getTime();
  const rows: DashboardSummary['hourly'] = [];
  for (let t = first; t <= last; t += 3_600_000) {
    rows.push(byHour.get(t) ?? { hour: new Date(t).toISOString(), orders: 0, revenue_cents: 0 });
  }
  return rows;
}

/**
 * Alertes levées par le job temps réel : échecs de paiement et pic de commandes (5 dernières minutes),
 * ruptures proches (la plus urgente d'abord) et entrepôts au-dessus de 90 %.
 */
function LiveAlerts({ summary }: { summary?: DashboardSummary }) {
  const activity = summary?.activity_alerts ?? [];
  const alerts = summary?.stock_alerts ?? [];
  const saturated = (summary?.warehouses ?? []).filter((w) => w.near_full);
  const products = useProductsByIds(alerts.map((a) => a.product_id));
  const byId = new Map(products.data?.map((p) => [p.product_id, p]));
  const names = useWarehouseNames(saturated.length > 0);
  const nameOf = new Map(names.data?.map((w) => [w.id, w.name]));
  const count = activity.length + alerts.length + saturated.length;

  return (
    <section aria-live="polite" className="flex flex-col gap-3 rounded-[22px] border border-line bg-surface p-5">
      <div className="flex items-baseline justify-between gap-2">
        <h2 className="m-0 text-[17px] font-bold">Alertes en direct</h2>
        <span className={`text-sm font-semibold ${count ? 'text-bad' : 'text-muted'}`}>{count ? `${count} en cours` : 'Aucune'}</span>
      </div>
      <p className="m-0 text-xs text-muted">
        Paiements : au moins 3 refus et 20 % des paiements en 5 min. Pic : au moins 20 commandes en 5 min et 3 fois la moyenne
        de l'heure d'avant. Une rupture proche disparaît quand le produit ne se vend plus depuis 5 min ou que son stock tient de
        nouveau plus de 30 min ; une saturation, quand l'entrepôt repasse sous 90 %. Réévaluées chaque minute.
      </p>
      {!summary ? (
        <p className="m-0 text-muted">Chargement…</p>
      ) : count === 0 ? (
        <p className="m-0 text-sm text-muted">Aucun échec de paiement anormal, pic de commandes, rupture proche ni entrepôt au-dessus de 90 %.</p>
      ) : (
        <ul className="m-0 flex max-h-[300px] list-none flex-col gap-2 overflow-y-auto p-0">
          {activity.map((a) => (
            <ActivityAlertItem key={a.kind} alert={a} />
          ))}
          {alerts.map((a) => (
            <StockAlertItem key={`p${a.product_id}`} alert={a} product={byId.get(a.product_id)} />
          ))}
          {saturated.map((w) => (
            <li key={`w${w.warehouse_id}`} className="flex items-center gap-3 rounded-2xl bg-warn-bg px-4 py-3">
              <div className="flex min-w-0 flex-1 flex-col">
                <span className="truncate font-semibold">{nameOf.get(w.warehouse_id) ?? `Entrepôt #${w.warehouse_id}`}</span>
                <span className="text-xs text-muted">
                  Saturation proche · {w.used_units.toLocaleString('fr-FR')} / {w.capacity_units.toLocaleString('fr-FR')} unités
                  {w.near_full_since && ` · ${formatSince(w.near_full_since)}`}
                </span>
              </div>
              <Badge tone="warn">{pct(w.fill_rate)}</Badge>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** Échec de paiement ou pic de commandes : ce qui a été mesuré sur 5 min, comparé à quoi, depuis quand. */
function ActivityAlertItem({ alert: a }: { alert: DashboardSummary['activity_alerts'][number] }) {
  const ref = a.reference.toLocaleString('fr-FR', { maximumFractionDigits: 1 });
  if (a.kind === 'payment_failures') {
    // reference = part des paiements refusés (%) : on en déduit le nombre de paiements tentés.
    const attempts = a.reference > 0 ? Math.round((a.observed * 100) / a.reference) : a.observed;
    return (
      <li className="flex items-center gap-3 rounded-2xl bg-bad-bg px-4 py-3">
        <div className="flex min-w-0 flex-1 flex-col">
          <span className="truncate font-semibold">Trop de paiements refusés</span>
          <span className="text-xs text-muted">
            {a.observed.toLocaleString('fr-FR')} refus sur {attempts.toLocaleString('fr-FR')} paiement{attempts > 1 ? 's' : ''} en 5 min ·{' '}
            {formatSince(a.raised_at)}
          </span>
        </div>
        <Badge tone="bad">{ref} % refusés</Badge>
      </li>
    );
  }
  const factor = a.reference > 0 ? `× ${(a.observed / a.reference).toLocaleString('fr-FR', { maximumFractionDigits: 1 })}` : 'Pic';
  return (
    <li className="flex items-center gap-3 rounded-2xl bg-info-bg px-4 py-3">
      <div className="flex min-w-0 flex-1 flex-col">
        <span className="truncate font-semibold">Pic de commandes</span>
        <span className="text-xs text-muted">
          {plural(a.observed, 'commande')} en 5 min, contre {ref} en moyenne l'heure d'avant · {formatSince(a.raised_at)}
        </span>
      </div>
      <Badge tone="info">{factor}</Badge>
    </li>
  );
}

/** Taux de rupture = produits en vente sans aucune unité ÷ produits en vente (voir useOutOfStock). */
function StockoutKpi({ selected, onClick }: { selected: boolean; onClick: () => void }) {
  const { activeCount, out, error, loading } = useOutOfStock();
  if (error) return <Kpi label="Taux de rupture" value="—" hint={error.message} selected={selected} onClick={onClick} />;
  if (loading || activeCount === undefined) {
    return <Kpi label="Taux de rupture" value="…" hint="Calcul en cours" selected={selected} onClick={onClick} />;
  }

  const n = out.length;
  const rate = activeCount ? (n / activeCount) * 100 : 0;
  return (
    <Kpi
      label="Taux de rupture"
      value={`${rate.toFixed(1).replace('.', ',')} %`}
      hint={`${n} produit${n > 1 ? 's' : ''} sur ${activeCount} en vente ${n > 1 ? "n'ont" : "n'a"} plus de stock`}
      warn={n > 0}
      selected={selected}
      onClick={onClick}
    />
  );
}

/** Carte KPI cliquable : ouvre ou ferme son panneau de détail (aria-expanded, contrôle #kpi-detail). */
function Kpi({
  label,
  value,
  hint,
  warn,
  delta,
  selected,
  onClick,
}: {
  label: string;
  value: string;
  hint: string;
  warn?: boolean;
  delta?: React.ReactNode;
  selected: boolean;
  onClick: () => void;
}) {
  // Seule la carte du taux de rupture l'utilise : rouge comme « en rupture » partout ailleurs.
  const tone = warn ? 'border-bad-bg bg-bad-bg text-bad' : 'border-line bg-surface';
  return (
    <button
      type="button"
      onClick={onClick}
      aria-expanded={selected}
      aria-controls="kpi-detail"
      className={`flex min-h-[150px] cursor-pointer flex-col items-start gap-2 rounded-[22px] border p-5 text-left font-[inherit] text-ink transition-shadow hover:shadow-md ${tone} ${selected ? 'ring-2 ring-accent' : ''}`}
    >
      <span className={`text-sm font-semibold ${warn ? 'text-bad' : 'text-muted'}`}>{label}</span>
      <span className={`mt-auto text-[40px] leading-none font-extrabold tracking-tight ${warn ? 'text-bad' : ''}`}>{value}</span>
      {delta}
      <span className={`text-xs ${warn ? 'font-semibold text-bad' : 'text-muted'}`}>{hint}</span>
    </button>
  );
}

function LowStock() {
  // Fourchette saisie (en texte, pour laisser l'utilisateur effacer un champ pendant la frappe).
  const [minInput, setMinInput] = useState('0');
  const [maxInput, setMaxInput] = useState(String(LOW_STOCK_THRESHOLD));
  const [range, setRange] = useState({ min: 0, max: LOW_STOCK_THRESHOLD });
  const rangeError = parseRange(minInput, maxInput).error;

  // On n'interroge qu'une fois la saisie valide et stable (300 ms).
  useEffect(() => {
    const parsed = parseRange(minInput, maxInput);
    if (parsed.error) return;
    const t = setTimeout(() => setRange({ min: parsed.min, max: parsed.max }), 300);
    return () => clearTimeout(t);
  }, [minInput, maxInput]);

  // Le service Stock filtre « ≤ max », trié du plus bas au plus haut ; le minimum est appliqué ici.
  // Il ne connaît pas le statut catalogue : les premières lignes peuvent être des produits archivés ou
  // absents du catalogue. On en demande donc 200 (le maximum de productsByIds) avant de les écarter.
  const low = useLowStock(range.max, 200);
  const inRange = (low.data ?? []).filter((s) => s.total_quantity >= range.min);
  const ids = inRange.map((s) => s.product_id);
  const products = useProductsByIds(ids);
  const byId = new Map(products.data?.map((p) => [p.product_id, p]));
  const rows = inRange
    .map((s) => ({ stock: s, product: byId.get(s.product_id) }))
    .filter((r) => r.product?.status === 'active');

  const out = rows.filter((r) => r.stock.total_quantity === 0).length;
  const truncated = (low.data?.length ?? 0) >= 200;
  const error = low.error ?? products.error;
  const loading = low.isPending || (ids.length > 0 && products.isPending);
  const isDefault = range.min === 0 && range.max === LOW_STOCK_THRESHOLD;

  return (
    <section id={LOW_STOCK_ID} className="flex scroll-mt-4 flex-col gap-3 rounded-[22px] border border-line bg-surface p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-col">
          <h2 className="m-0 text-[17px] font-bold">{isDefault ? 'Ruptures et stocks bas' : `Stock entre ${range.min} et ${range.max}`}</h2>
          <span className="text-xs text-muted">
            {rows.length} produit{rows.length > 1 ? 's' : ''} actif{rows.length > 1 ? 's' : ''}
            {out > 0 && ` · dont ${out} en rupture`}
          </span>
        </div>
        <fieldset className="m-0 flex flex-wrap items-end gap-2 border-0 p-0">
          <legend className="sr-only">Fourchette de stock</legend>
          <label className="flex flex-col gap-1 text-xs font-semibold text-muted">
            Stock min.
            <input className={`${fieldClass} w-24`} inputMode="numeric" value={minInput} aria-invalid={!!rangeError} onChange={(e) => setMinInput(e.target.value)} />
          </label>
          <label className="flex flex-col gap-1 text-xs font-semibold text-muted">
            Stock max.
            <input className={`${fieldClass} w-24`} inputMode="numeric" value={maxInput} aria-invalid={!!rangeError} onChange={(e) => setMaxInput(e.target.value)} />
          </label>
          {!isDefault && (
            <Button
              onClick={() => {
                setMinInput('0');
                setMaxInput(String(LOW_STOCK_THRESHOLD));
              }}
            >
              Réinitialiser
            </Button>
          )}
        </fieldset>
      </div>
      {rangeError && <span className="text-xs font-semibold text-bad">{rangeError}</span>}
      {truncated && (
        <Notice tone="warn">Plus de 200 lignes de stock sous {range.max} : seules les 200 plus basses sont examinées.</Notice>
      )}
      {error ? (
        <Notice tone="bad">{error.message}</Notice>
      ) : loading ? (
        <p className="m-0 text-muted">Chargement…</p>
      ) : rows.length === 0 ? (
        <p className="m-0 text-muted">Aucun produit actif dans cette fourchette.</p>
      ) : (
        <ul className="m-0 flex max-h-[440px] list-none flex-col gap-2 overflow-y-auto p-0">
          {rows.map(({ stock, product }) => (
            <li key={stock.product_id} className="flex flex-wrap items-center gap-3 rounded-2xl bg-surface-2 px-4 py-3">
              <div className="flex min-w-[200px] flex-1 flex-col">
                <span className="font-semibold">{product!.name}</span>
                <span className="text-xs text-muted">
                  {CATEGORY_LABELS[product!.category]} · #{stock.product_id}
                </span>
              </div>
              <span className="text-sm font-bold">{stock.total_quantity === 0 ? 'plus aucune unité' : `${stock.total_quantity} en stock`}</span>
              <LevelBadge quantity={stock.total_quantity} />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function LevelBadge({ quantity }: { quantity: number }) {
  const level = stockLevel(quantity);
  if (level === 'out') return <Badge tone="bad">Rupture</Badge>;
  if (level === 'low') return <Badge tone="warn">Stock bas</Badge>;
  return null;
}

function parseRange(minInput: string, maxInput: string): { min: number; max: number; error?: string } {
  const isInt = (v: string) => /^\d+$/.test(v.trim());
  if (!isInt(minInput) || !isInt(maxInput)) return { min: 0, max: 0, error: 'Nombres entiers attendus.' };
  const min = Number(minInput);
  const max = Number(maxInput);
  if (min > max) return { min, max, error: 'Le minimum doit être inférieur ou égal au maximum.' };
  return { min, max };
}