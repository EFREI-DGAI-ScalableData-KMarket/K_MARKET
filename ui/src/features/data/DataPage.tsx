import { useState } from 'react';
import { formatDateTime, formatRelative } from '../../lib/format';
import { Badge, Notice } from '../../ui/ui';
import { TASKS, taskState, useDataCatalog, useTaskHeartbeats, type DatasetEntry, type TaskStatus } from './api';

/**
 * Page « Données » : les deux questions d'exploitation du data lake.
 * 1. Les tâches planifiées sont-elles passées ? (exports vers raw, pipeline, réconciliation, purge)
 * 2. Que contient le lake, d'où vient chaque jeu de données, qui en est responsable, quand a-t-il été mis à jour ?
 *    C'est le catalogue de données demandé par le sujet (volet 2), lu dans metadata/data_catalog.
 */
export function DataPage() {
  // Filtre du catalogue par zone : un clic sur une carte, un second clic sur la même carte remet tout.
  const [zone, setZone] = useState<string | null>(null);
  const catalog = useDataCatalog();
  return (
    <section className="flex flex-col gap-5">
      <div>
        <h1 className="m-0 text-[28px] font-extrabold tracking-tight">Données</h1>
        <p className="m-0 text-sm text-muted">Tâches planifiées et catalogue du data lake (MinIO, bucket kmarket-lake)</p>
      </div>
      <Tasks />
      <Zones selected={zone} counts={countByZone(catalog.data?.datasets)} onSelect={(z) => setZone((cur) => (cur === z ? null : z))} />
      <Catalog catalog={catalog} zone={zone} onClear={() => setZone(null)} />
    </section>
  );
}

const STATUS: Record<TaskStatus, { tone: 'ok' | 'warn' | 'neutral'; label: string }> = {
  ok: { tone: 'ok', label: 'OK' },
  late: { tone: 'warn', label: 'En retard' },
  never: { tone: 'neutral', label: 'Pas encore passée' },
};

const time = (ms: number) => new Date(ms).toISOString();

function Tasks() {
  const beats = useTaskHeartbeats();
  return (
    <section className="overflow-hidden rounded-[22px] border border-line bg-surface">
      <div className="flex flex-col gap-1 p-5 pb-3">
        <h2 className="m-0 text-[17px] font-bold">Tâches planifiées</h2>
        <p className="m-0 text-xs text-muted">
          Dernière réussite publiée par chaque service dans Prometheus. Les exports tournent chaque nuit à 2 h UTC et, en
          rattrapage, au démarrage du service (une machine en veille la nuit manquerait sinon l'export).
        </p>
      </div>
      {beats.error && (
        <div className="px-5 pb-4">
          <Notice tone="bad">{beats.error.message}</Notice>
        </div>
      )}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[720px] border-collapse text-sm">
          <thead>
            <tr className="bg-surface-2 text-left text-xs text-muted">
              <th className="px-5 py-3 font-semibold">Tâche</th>
              <th className="px-5 py-3 font-semibold">Statut</th>
              <th className="px-5 py-3 font-semibold">Dernière réussite</th>
              <th className="px-5 py-3 font-semibold">Prochaine</th>
              <th className="px-5 py-3 font-semibold">Rythme</th>
            </tr>
          </thead>
          <tbody>
            {TASKS.map((def) => {
              const last = beats.data?.get(def.task);
              const { status, next } = taskState(def, last);
              return (
                <tr key={def.task} className="border-t border-line align-top">
                  <td className="px-5 py-3.5">
                    <div className="font-semibold">{def.label}</div>
                    <div className="text-xs text-muted">
                      {def.detail} · <code>{def.service}</code>
                    </div>
                  </td>
                  <td className="px-5 py-3.5">
                    {beats.data ? <Badge tone={STATUS[status].tone}>{STATUS[status].label}</Badge> : <span className="text-muted">…</span>}
                  </td>
                  <td className="px-5 py-3.5">
                    {last !== undefined ? (
                      <span title={formatDateTime(time(last))}>{formatRelative(time(last))}</span>
                    ) : (
                      <span className="text-xs text-muted">pas depuis le démarrage du service (ou service arrêté)</span>
                    )}
                  </td>
                  <td className="px-5 py-3.5 text-muted">{next !== null ? formatDateTime(time(next)) : '—'}</td>
                  <td className="px-5 py-3.5 text-muted">
                    {def.schedule.kind === 'daily'
                      ? `chaque nuit à ${def.schedule.hourUtc} h UTC${def.startup ? ' + au démarrage' : ''}`
                      : def.schedule.minutes === 1
                        ? 'toutes les minutes'
                        : `toutes les ${def.schedule.minutes} min`}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

const ZONES = [
  { zone: 'raw', label: 'Raw', text: 'Les données telles quelles : exports des bases (JSON) et événements Kafka. Jamais modifiées.' },
  { zone: 'staging', label: 'Staging', text: 'Nettoyées : types vérifiés, doublons retirés, email remplacé par un pseudonyme. Lignes invalides en quarantaine.' },
  { zone: 'curated', label: 'Curated', text: 'Croisées et enrichies : prêtes à analyser.' },
  { zone: 'consumption', label: 'Consumption', text: "Agrégats prêts à lire : ventes par heure (« hier »), historique des entrepôts." },
];

const countByZone = (datasets?: DatasetEntry[]) =>
  (datasets ?? []).reduce<Record<string, number>>((acc, d) => ({ ...acc, [d.zone]: (acc[d.zone] ?? 0) + 1 }), {});

/** Les quatre zones, dans l'ordre du pipeline : la carte du lake, et le filtre du catalogue. */
function Zones({ selected, counts, onSelect }: { selected: string | null; counts: Record<string, number>; onSelect: (zone: string) => void }) {
  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
      {ZONES.map((z, i) => {
        const on = selected === z.zone;
        return (
          <button
            key={z.zone}
            type="button"
            aria-pressed={on}
            onClick={() => onSelect(z.zone)}
            className={`flex cursor-pointer flex-col gap-1 rounded-2xl border bg-surface p-4 text-left font-[inherit] text-ink transition-colors hover:bg-surface-2 ${
              on ? 'border-accent ring-2 ring-accent ring-inset' : 'border-line'
            }`}
          >
            <span className="flex items-center justify-between text-xs font-bold text-muted">
              <span>
                {i + 1}. <code>{z.zone}/</code>
              </span>
              <span>{counts[z.zone] ?? 0} jeu{(counts[z.zone] ?? 0) > 1 ? 'x' : ''}</span>
            </span>
            <span className="font-bold">{z.label}</span>
            <span className="text-xs text-muted">{z.text}</span>
          </button>
        );
      })}
    </div>
  );
}

const ZONE_TONE: Record<string, 'neutral' | 'info' | 'ok' | 'warn'> = { raw: 'neutral', staging: 'info', curated: 'ok', consumption: 'warn' };

function Catalog({ catalog, zone, onClear }: { catalog: ReturnType<typeof useDataCatalog>; zone: string | null; onClear: () => void }) {
  const data = catalog.data;
  const rows = (data?.datasets ?? []).filter((d) => zone === null || d.zone === zone);
  const as = data?.datasets.find((d) => d.catalog_updated_at)?.catalog_updated_at;
  return (
    <section className="overflow-hidden rounded-[22px] border border-line bg-surface">
      <div className="flex flex-col gap-1 p-5 pb-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="m-0 text-[17px] font-bold">
            Catalogue de données{zone ? ` — zone ${zone} (${rows.length})` : ''}
          </h2>
          {zone && (
            <button type="button" onClick={onClear} className="cursor-pointer border-0 bg-transparent p-0 font-[inherit] text-sm font-semibold text-accent underline">
              Voir les 4 zones
            </button>
          )}
        </div>
        <p className="m-0 text-xs text-muted">
          Pour chaque jeu de données : d'où il vient, à qui s'adresser (rôle et compte), ses données personnelles et sa
          dernière mise à jour. Cliquez une zone ci-dessus pour filtrer. Écrit par le pipeline à chaque passage
          (<code>metadata/data_catalog</code>)
          {as ? `, dernier calcul ${formatRelative(as)}` : ''}.
        </p>
      </div>
      <div className="flex flex-col gap-3 px-5 pb-4">
        {catalog.error && <Notice tone="bad">{catalog.error.message}</Notice>}
        {data?.status === 'unavailable' && (
          <Notice tone="warn">
            Catalogue illisible : lake arrêté (make up-all) ou pipeline pas encore passé (make lake-run).
          </Notice>
        )}
      </div>
      {data?.status === 'ok' && rows.length === 0 && (
        <p className="m-0 px-5 pb-5 text-sm text-muted">Aucun jeu de données décrit dans cette zone pour l'instant (prochain passage du pipeline).</p>
      )}
      {data?.status === 'ok' && rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[900px] border-collapse text-sm">
            <thead>
              <tr className="bg-surface-2 text-left text-xs text-muted">
                <th className="px-5 py-3 font-semibold">Jeu de données</th>
                <th className="px-5 py-3 font-semibold">Zone</th>
                <th className="px-5 py-3 font-semibold">Source</th>
                <th className="px-5 py-3 font-semibold">À qui s'adresser</th>
                <th className="px-5 py-3 font-semibold">Données personnelles</th>
                <th className="px-5 py-3 text-right font-semibold">Lignes / fichiers</th>
                <th className="px-5 py-3 text-right font-semibold">Version</th>
                <th className="px-5 py-3 font-semibold">Mis à jour</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((d) => (
                <DatasetRow key={`${d.zone}/${d.dataset_name}`} d={d} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function DatasetRow({ d }: { d: DatasetEntry }) {
  const raw = d.format === 'json';
  const written = d.row_count !== null;
  return (
    <tr className="border-t border-line align-top">
      <td className="px-5 py-3.5">
        <div className="font-semibold">{d.dataset_name}</div>
        <div className="text-xs text-muted">{d.description ?? ''}</div>
        <code className="text-xs text-muted">{d.path}</code>
      </td>
      <td className="px-5 py-3.5">
        <Badge tone={ZONE_TONE[d.zone] ?? 'neutral'}>{d.zone}</Badge>
      </td>
      <td className="px-5 py-3.5 text-muted">{d.source_service ?? '—'}</td>
      <td className="px-5 py-3.5 text-xs">
        <div title="Responsable métier : ce que la donnée veut dire, sa qualité">{d.business_owner ?? '—'}</div>
        <div className="text-muted" title="Responsable technique : le pipeline qui la produit">{d.technical_owner ? `tech. ${d.technical_owner}` : ''}</div>
      </td>
      <td className="px-5 py-3.5 text-xs">{d.pii_fields ?? '—'}</td>
      <td className="px-5 py-3.5 text-right tabular-nums">
        {raw
          ? d.file_count !== null
            ? `${d.file_count.toLocaleString('fr-FR')} fichier${d.file_count > 1 ? 's' : ''}`
            : '—'
          : written
            ? d.row_count!.toLocaleString('fr-FR')
            : '—'}
      </td>
      <td className="px-5 py-3.5 text-right tabular-nums">
        {raw ? <span className="text-xs text-muted">JSON, sans version</span> : d.delta_version !== null ? `v${d.delta_version}` : '—'}
      </td>
      <td className="px-5 py-3.5">
        {d.last_updated_at ? (
          <span title={formatDateTime(d.last_updated_at)}>{formatRelative(d.last_updated_at)}</span>
        ) : (
          <span className="text-xs text-muted">{raw ? 'aucun fichier' : 'pas encore écrit'}</span>
        )}
      </td>
    </tr>
  );
}
