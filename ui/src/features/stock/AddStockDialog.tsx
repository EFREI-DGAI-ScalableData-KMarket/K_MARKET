import { useEffect, useRef, useState, type FormEvent, type SyntheticEvent } from 'react';
import { createPortal } from 'react-dom';
import { Button, Notice, fieldClass } from '../../ui/ui';
import { useCreateStock, useWarehouseFill } from './api';
import { capacityCheck } from './capacity';

/**
 * Ajouter un produit dans un entrepôt où il n'a pas encore de stock (POST /stock). Les entrepôts pleins sont grisés ;
 * au-dessus de 90 % l'ajout reste possible, avec un avertissement. Même construction que AdjustStockDialog (portail).
 */
export function AddStockDialog({ productId, existing, onClose }: { productId: number; existing: number[]; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const create = useCreateStock();
  const fill = useWarehouseFill(true);
  const choices = (fill.data ?? []).filter((w) => !existing.includes(w.id));
  const [warehouseId, setWarehouseId] = useState<number | null>(null);
  const [value, setValue] = useState('');
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const d = dialog.current;
    if (d && !d.open) d.showModal();
  }, []);

  const parsed = /^\d+$/.test(value.trim()) ? Number(value.trim()) : null;
  const capacity = capacityCheck(choices.find((w) => w.id === warehouseId), parsed ?? 0);

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    e.stopPropagation();
    if (warehouseId === null) return setError('Choisissez un entrepôt');
    if (parsed === null) return setError('Nombre entier positif ou nul attendu');
    if (capacity?.over) return setError(`Pas assez de place : ${capacity.free.toLocaleString('fr-FR')} unités au plus`);
    create.mutate({ productId, warehouseId, quantity: parsed }, { onSuccess: () => dialog.current?.close() });
  }

  const handleClose = (e: SyntheticEvent) => {
    e.stopPropagation();
    onClose();
  };

  return createPortal(
    <dialog
      ref={dialog}
      onClose={handleClose}
      aria-label="Ajouter dans un entrepôt"
      className="m-auto w-[min(440px,calc(100vw-24px))] rounded-[22px] border border-line bg-surface p-0 text-ink shadow-2xl"
    >
      <form onSubmit={onSubmit} noValidate className="flex flex-col gap-4 p-6">
        <div className="flex flex-col gap-0.5">
          <h2 className="m-0 text-xl font-extrabold">Ajouter dans un entrepôt</h2>
          <span className="text-sm text-muted">Produit #{productId}</span>
        </div>

        {fill.error && <Notice tone="bad">{fill.error.message}</Notice>}
        {fill.data && choices.length === 0 ? (
          <Notice tone="neutral">Le produit est déjà présent dans tous les entrepôts : utilisez « Ajuster ».</Notice>
        ) : (
          <>
            <label className="flex flex-col gap-1.5 text-sm font-semibold">
              Entrepôt
              <select
                autoFocus
                className={fieldClass}
                value={warehouseId ?? ''}
                onChange={(e) => {
                  setWarehouseId(e.target.value ? Number(e.target.value) : null);
                  setError(null);
                }}
              >
                <option value="">Choisir…</option>
                {choices.map((w) => (
                  <option key={w.id} value={w.id} disabled={w.used_units >= w.capacity_units}>
                    {w.name} · {Math.round(w.fill_rate * 100)} %{w.used_units >= w.capacity_units ? ' (plein)' : w.status === 'near_full' ? ' (saturation proche)' : ''}
                  </option>
                ))}
              </select>
            </label>

            <label className="flex flex-col gap-1.5 text-sm font-semibold">
              Quantité reçue
              <input
                inputMode="numeric"
                className={fieldClass}
                value={value}
                aria-invalid={!!error}
                onChange={(e) => {
                  setValue(e.target.value);
                  setError(null);
                }}
              />
            </label>

            {error && <span className="text-xs font-semibold text-bad">{error}</span>}
            {capacity && (
              <p className={`m-0 text-xs ${capacity.over ? 'font-semibold text-bad' : capacity.nearFull ? 'font-semibold text-warn' : 'text-muted'}`}>
                {capacity.text}
                {capacity.over ? ' : capacité dépassée' : capacity.nearFull ? ' : saturation proche (au-dessus de 90 %)' : ''}
              </p>
            )}
          </>
        )}

        {create.error && <Notice tone="bad">{create.error.message}</Notice>}

        <div className="flex justify-end gap-2">
          <Button onClick={() => dialog.current?.close()}>Annuler</Button>
          <Button type="submit" variant="primary" disabled={create.isPending || choices.length === 0}>
            {create.isPending ? 'Enregistrement…' : 'Ajouter'}
          </Button>
        </div>
      </form>
    </dialog>,
    document.body,
  );
}
