import { formatDateTime } from '../../lib/format';
import { Button, Notice } from '../../ui/ui';
import { useKpiDetail, type KpiName } from './api';
import { DEFINITIONS, formatKpi, type CardId } from './kpis';

/**
 * Panneau ouvert au clic sur une carte KPI : définition, source, puis heure par heure aujourd'hui contre hier.
 * Le taux de rupture n'a pas d'historique : définition et source seulement.
 */
export function KpiDetailPanel({ card, onClose }: { card: CardId; onClose: () => void }) {
  const kpi: KpiName | null = card === 'stockout' ? null : card;
  const detail = useKpiDetail(kpi);
  const def = DEFINITIONS[card];

  return (
    <section id="kpi-detail" aria-label={`Détail : ${def.title}`} className="flex flex-col gap-4 rounded-[22px] border border-line bg-surface p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="flex flex-col gap-1">
          <h2 className="m-0 text-[17px] font-bold">{def.title}</h2>
          <p className="m-0 max-w-3xl text-sm">{def.definition}</p>
          <p className="m-0 max-w-3xl text-xs text-muted">Source : {def.source}</p>
        </div>
        <Button onClick={onClose} aria-label="Fermer le détail">
          Fermer
        </Button>
      </div>

      {kpi !== null &&
        (detail.error ? (
          <Notice tone="bad">{detail.error.message}</Notice>
        ) : !detail.data ? (
          <p className="m-0 text-muted">Chargement…</p>
        ) : (
          <>
            {detail.data.history_status === 'no_history' && (
              <Notice tone="neutral">Hier n'est pas encore disponible dans le data lake : seule la journée en cours est affichée.</Notice>
            )}
            <HoursChart kpi={kpi} hours={detail.data.hours} />
            {detail.data.history_as_of && (
              <span className="text-xs text-muted">Historique calculé le {formatDateTime(detail.data.history_as_of)}</span>
            )}
          </>
        ))}
    </section>
  );
}

/** 24 heures locales : barre pleine = aujourd'hui, barre claire = hier. Une heure à venir n'a pas de barre aujourd'hui. */
function HoursChart({ kpi, hours }: { kpi: KpiName; hours: { hour: number; today: number | null; yesterday: number | null }[] }) {
  const max = Math.max(1, ...hours.flatMap((h) => [h.today ?? 0, h.yesterday ?? 0]));
  const label = hours
    .filter((h) => h.today !== null || h.yesterday !== null)
    .map((h) => `${h.hour} h : aujourd'hui ${formatKpi(kpi, h.today)}, hier ${formatKpi(kpi, h.yesterday)}`)
    .join(' ; ');

  return (
    <div className="flex flex-col gap-2">
      <div className="flex gap-4 text-xs text-muted" aria-hidden="true">
        <span className="flex items-center gap-1.5">
          <span className="inline-block size-3 rounded-sm bg-accent" /> Aujourd'hui
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block size-3 rounded-sm bg-line" /> Hier
        </span>
      </div>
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
