import { getRoles } from '../../auth/auth';
import { can } from '../../auth/permissions';
import { formatRelative } from '../../lib/format';
import { Badge, Notice } from '../../ui/ui';
import { useLogistics, type LakeWarehouse, type LogisticsSummary, type ShipmentStatus } from './api';
import { historyOf, pct, SHIPMENT_ORDER, shipmentShares, sparkline } from './fill';
import { ShipmentsTable } from './ShipmentsTable';

export function LogisticsPage() {
  const canRead = can(getRoles(), 'warehouses.read');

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
          <LakeSection />
          <ShipmentsTable />
        </>
      )}
    </section>
  );
}

/** Remplissage et répartition des expéditions : calculés par Spark dans le data lake (zone consumption). */
function LakeSection() {
  const logistics = useLogistics();
  const data = logistics.data;

  if (logistics.isPending) return <p className="m-0 text-muted">Chargement…</p>;
  if (logistics.error) return <Notice tone="bad">{logistics.error.message}</Notice>;
  if (!data || data.status === 'no_data') {
    return (
      <Notice tone="neutral">
        Pas encore de chiffres dans le data lake : le remplissage apparaîtra après le prochain passage du pipeline
        logistique (toutes les 10 minutes).
      </Notice>
    );
  }
  return (
    <>
      <Warehouses data={data} />
      <ShipmentsChart data={data} />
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
      {data.data_as_of && (
        <span className="text-xs text-muted">
          Calcul du data lake {formatRelative(data.data_as_of)} (Kafka → raw → curated → consumption)
        </span>
      )}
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

function WarehouseCard({ warehouse: w, history, threshold }: { warehouse: LakeWarehouse; history: number[]; threshold: number }) {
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

const STATUS: Record<ShipmentStatus, { label: string; bar: string }> = {
  preparing: { label: 'En préparation', bar: 'bg-muted' },
  shipped: { label: 'Expédiées', bar: 'bg-info' },
  delivered: { label: 'Livrées', bar: 'bg-ok' },
};

/** Répartition des expéditions par statut et par entrepôt (le tableau en dessous sert à les faire avancer). */
function ShipmentsChart({ data }: { data: LogisticsSummary }) {
  const names = new Map(data.warehouses.map((w) => [w.warehouse_id, w.name]));

  return (
    <section className="flex flex-col gap-4 rounded-[22px] border border-line bg-surface p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h2 className="m-0 text-[17px] font-bold">Expéditions par statut</h2>
        <ul className="m-0 flex list-none flex-wrap gap-4 p-0 text-xs text-muted">
          {SHIPMENT_ORDER.map((s) => (
            <li key={s} className="flex items-center gap-1.5">
              <span aria-hidden="true" className={`size-2.5 rounded-full ${STATUS[s].bar}`} />
              {STATUS[s].label}
            </li>
          ))}
        </ul>
      </div>
      <div className="flex flex-col gap-3">
        {data.shipments.map((row) => {
          const { total, shares } = shipmentShares(row);
          const name = names.get(row.warehouse_id) ?? `Entrepôt ${row.warehouse_id}`;
          const summary = SHIPMENT_ORDER.map((s) => `${row[s]} ${STATUS[s].label.toLowerCase()}`).join(', ');
          return (
            <div key={row.warehouse_id} className="flex flex-col gap-1.5">
              <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm">
                <span className="font-semibold">{name}</span>
                <span className="text-xs text-muted">{total ? summary : 'aucune expédition'}</span>
              </div>
              <div role="img" aria-label={`${name} : ${summary}`} className="flex h-3 overflow-hidden rounded-full bg-surface-2">
                {SHIPMENT_ORDER.map((s) => (shares[s] > 0 ? <div key={s} className={STATUS[s].bar} style={{ width: `${shares[s]}%` }} /> : null))}
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
