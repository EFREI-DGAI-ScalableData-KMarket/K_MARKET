import { useState } from 'react';
import { getRoles } from '../../auth/auth';
import { can } from '../../auth/permissions';
import { formatRelative } from '../../lib/format';
import { Badge, Notice } from '../../ui/ui';
import { useLogistics, type Warehouse, type LogisticsSummary, type ShipmentFilter, type ShipmentStatus } from './api';
import { donutSegments, historyOf, pct, SHIPMENT_ORDER, shipmentCounts, sparkline } from './fill';
import { ShipmentsTable } from './ShipmentsTable';

export function LogisticsPage() {
  const canRead = can(getRoles(), 'warehouses.read');
  // Filtre du tableau des expéditions, réglé aussi par le camembert.
  const [filter, setFilter] = useState<ShipmentFilter>({ warehouseId: null, status: null });

  return (
    <section className="flex flex-col gap-5">
      <div>
        <h1 className="m-0 text-[28px] font-extrabold tracking-tight">Logistique</h1>
        <p className="m-0 text-sm text-muted">Remplissage des entrepôts et suivi des expéditions</p>
      </div>

      {!canRead ? (
        <Notice>Les entrepôts et les expéditions sont réservés aux rôles admin, logistics et analyst.</Notice>
      ) : (
        <>
          <LogisticsSection filter={filter} onFilterChange={setFilter} />
          <ShipmentsTable filter={filter} onFilterChange={setFilter} />
        </>
      )}
    </section>
  );
}

type FilterProps = { filter: ShipmentFilter; onFilterChange: (f: ShipmentFilter) => void };

/**
 * Remplissage (état courant du flux temps réel, courbes du data lake) et répartition des expéditions (data lake).
 */
function LogisticsSection({ filter, onFilterChange }: FilterProps) {
  const logistics = useLogistics();
  const data = logistics.data;

  if (logistics.isPending) return <p className="m-0 text-muted">Chargement…</p>;
  if (logistics.error) return <Notice tone="bad">{logistics.error.message}</Notice>;
  if (!data || data.status === 'no_data') {
    return (
      <Notice tone="neutral">
        Pas encore de remplissage d'entrepôt : ni le job temps réel (make status) ni le pipeline du lake (toutes les
        10 minutes) n'ont encore écrit de chiffres.
      </Notice>
    );
  }
  return (
    <>
      <Warehouses data={data} />
      <ShipmentsDonut data={data} filter={filter} onFilterChange={onFilterChange} />
    </>
  );
}

function Warehouses({ data }: { data: LogisticsSummary }) {
  const nearFull = data.warehouses.filter((w) => w.status === 'near_full').length;
  const threshold = pct(data.near_full_threshold);

  return (
    <section className="flex flex-col gap-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="m-0 text-[17px] font-bold">Entrepôts</h2>
        <span className={`text-sm font-semibold ${nearFull ? 'text-warn' : 'text-muted'}`}>
          {nearFull
            ? `${nearFull} en saturation proche (> ${threshold})`
            : `${data.warehouses.length} entrepôts, aucun au-dessus de ${threshold}`}
        </span>
      </div>
      <span className="text-xs text-muted">
        {data.fill_source === 'stream'
          ? `Remplissage en direct (Kafka → Spark temps réel${data.live_as_of ? `, ${formatRelative(data.live_as_of)}` : ''})`
          : 'Job temps réel arrêté : remplissage du dernier calcul du data lake'}
        {data.data_as_of && ` ; courbes du data lake ${formatRelative(data.data_as_of)} (Kafka → raw → curated → consumption)`}
      </span>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {data.warehouses.map((w) => (
          <WarehouseCard key={w.warehouse_id} warehouse={w} history={historyOf(data, w.warehouse_id)} threshold={data.near_full_threshold} />
        ))}
      </div>
    </section>
  );
}

const CHART_W = 240;
const CHART_H = 48;

function WarehouseCard({ warehouse: w, history, threshold }: { warehouse: Warehouse; history: number[]; threshold: number }) {
  const full = w.status === 'near_full';
  const width = `${Math.min(100, Math.max(0, w.fill_rate * 100))}%`;
  const points = sparkline(history, CHART_W, CHART_H);
  const thresholdY = CHART_H - threshold * CHART_H;

  return (
    <article className={`flex flex-col gap-3 rounded-[22px] border p-5 ${full ? 'border-warn bg-warn-bg' : 'border-line bg-surface'}`}>
      <div className="flex items-start justify-between gap-3">
        <h3 className="m-0 text-[15px] font-bold">{w.name}</h3>
        {full ? <Badge tone="warn">Saturation proche</Badge> : <Badge tone="ok">Normal</Badge>}
      </div>
      <span className={`text-[36px] leading-none font-extrabold ${full ? 'text-warn' : ''}`}>{pct(w.fill_rate)}</span>
      <div
        role="progressbar"
        aria-label={`Remplissage de ${w.name}`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(w.fill_rate * 100)}
        className="relative h-2.5 overflow-hidden rounded-full bg-surface-2"
      >
        <div className={`h-full rounded-full ${full ? 'bg-warn' : 'bg-accent'}`} style={{ width }} />
        {/* Repère du seuil d'alerte */}
        <div aria-hidden="true" className="absolute top-0 h-full w-0.5 bg-ink/40" style={{ left: `${threshold * 100}%` }} />
      </div>
      <span className="text-xs text-muted">
        {w.used_units.toLocaleString('fr-FR')} / {w.capacity_units.toLocaleString('fr-FR')} unités
      </span>
      {points && (
        <figure className="m-0 flex flex-col gap-1">
          <svg
            viewBox={`0 0 ${CHART_W} ${CHART_H}`}
            preserveAspectRatio="none"
            className="h-12 w-full"
            role="img"
            aria-label={`Remplissage de ${w.name} sur 24 heures : de ${pct(history[0])} à ${pct(history[history.length - 1])}`}
          >
            <line x1="0" x2={CHART_W} y1={thresholdY} y2={thresholdY} className="stroke-warn" strokeDasharray="4 4" strokeWidth="1" />
            <polyline points={points} fill="none" className={full ? 'stroke-warn' : 'stroke-accent'} strokeWidth="2" vectorEffect="non-scaling-stroke" />
          </svg>
          <figcaption className="text-xs text-muted">24 dernières heures (pointillés : seuil de {pct(threshold)})</figcaption>
        </figure>
      )}
    </article>
  );
}

const STATUS: Record<ShipmentStatus, { label: string; dot: string; stroke: string }> = {
  preparing: { label: 'En préparation', dot: 'bg-muted', stroke: 'stroke-muted' },
  shipped: { label: 'Expédiées', dot: 'bg-info', stroke: 'stroke-info' },
  delivered: { label: 'Livrées', dot: 'bg-ok', stroke: 'stroke-ok' },
};

const R = 52; // rayon de l'anneau (viewBox 140 × 140)
const CIRCUMFERENCE = 2 * Math.PI * R;

/**
 * Camembert des expéditions par statut (tous les entrepôts, ou celui choisi). Cliquer une part ou une ligne de la
 * légende filtre le tableau en dessous ; recliquer enlève le filtre. Les comptes viennent du lake (calcul périodique),
 * le tableau du service Stock (en direct) : ils peuvent différer de quelques expéditions entre deux calculs.
 */
function ShipmentsDonut({ data, filter, onFilterChange }: { data: LogisticsSummary } & FilterProps) {
  const counts = shipmentCounts(data.shipments, filter.warehouseId);
  const total = SHIPMENT_ORDER.reduce((sum, s) => sum + counts[s], 0);
  const segments = donutSegments(counts, CIRCUMFERENCE);
  const names = new Map(data.warehouses.map((w) => [w.warehouse_id, w.name]));
  const nameOf = (id: number) => names.get(id) ?? `Entrepôt ${id}`;
  const scope = filter.warehouseId === null ? 'tous les entrepôts' : nameOf(filter.warehouseId);
  const summary = SHIPMENT_ORDER.map((s) => `${counts[s]} ${STATUS[s].label.toLowerCase()}`).join(', ');
  const choices: { id: number | null; label: string }[] = [
    { id: null, label: 'Tous les entrepôts' },
    ...data.shipments.map((r) => ({ id: r.warehouse_id, label: nameOf(r.warehouse_id) })),
  ];

  const toggleStatus = (s: ShipmentStatus) => onFilterChange({ ...filter, status: filter.status === s ? null : s });

  return (
    <section className="flex flex-col gap-4 rounded-[22px] border border-line bg-surface p-5">
      <div className="flex flex-col">
        <h2 className="m-0 text-[17px] font-bold">Expéditions par statut</h2>
        <span className="text-xs text-muted">Cliquez un statut ou un entrepôt pour filtrer le tableau des expéditions.</span>
      </div>

      <div className="flex flex-wrap items-center gap-6">
        <svg viewBox="0 0 140 140" className="size-40 shrink-0" role="img" aria-label={`Expéditions, ${scope} : ${summary}`}>
          <g transform="rotate(-90 70 70)">
            <circle cx="70" cy="70" r={R} fill="none" className="stroke-surface-2" strokeWidth="22" />
            {segments.map((seg) => (
              <circle
                key={seg.status}
                cx="70"
                cy="70"
                r={R}
                fill="none"
                strokeWidth={filter.status === seg.status ? 26 : 22}
                strokeDasharray={`${seg.length} ${CIRCUMFERENCE - seg.length}`}
                strokeDashoffset={-seg.offset}
                className={`${STATUS[seg.status].stroke} cursor-pointer ${
                  filter.status && filter.status !== seg.status ? 'opacity-35' : ''
                }`}
                onClick={() => toggleStatus(seg.status)}
              />
            ))}
          </g>
          <text x="70" y="70" textAnchor="middle" dominantBaseline="central" className="fill-ink text-[22px] font-extrabold">
            {total}
          </text>
        </svg>

        <div className="flex min-w-[220px] flex-1 flex-col gap-2">
          {SHIPMENT_ORDER.map((s) => (
            <button
              key={s}
              type="button"
              aria-pressed={filter.status === s}
              onClick={() => toggleStatus(s)}
              className={`flex min-h-11 items-center justify-between gap-3 rounded-xl border px-3 text-left text-sm ${
                filter.status === s ? 'border-ink bg-surface-2 font-bold' : 'border-line hover:bg-surface-2'
              }`}
            >
              <span className="flex items-center gap-2">
                <span aria-hidden="true" className={`size-3 rounded-full ${STATUS[s].dot}`} />
                {STATUS[s].label}
              </span>
              <span className="tabular-nums">
                {counts[s]}{' '}
                <span className="text-xs text-muted">({total ? Math.round((counts[s] / total) * 100) : 0} %)</span>
              </span>
            </button>
          ))}
        </div>
      </div>

      <div className="flex flex-wrap gap-2" role="group" aria-label="Entrepôt">
        {choices.map(({ id, label }) => (
          <button
            key={id ?? 'all'}
            type="button"
            aria-pressed={filter.warehouseId === id}
            onClick={() => onFilterChange({ ...filter, warehouseId: id })}
            className={`min-h-9 rounded-full border px-3 text-sm ${
              filter.warehouseId === id ? 'border-ink bg-ink text-surface' : 'border-line hover:bg-surface-2'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {data.data_as_of && (
        <span className="text-xs text-muted">
          Comptes du data lake {formatRelative(data.data_as_of)} ; le tableau ci-dessous est en direct.
        </span>
      )}
    </section>
  );
}
