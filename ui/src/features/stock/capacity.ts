import { NEAR_FULL_RATE, type WarehouseFill } from './api';

const pct = (rate: number) => `${(rate * 100).toLocaleString('fr-FR', { maximumFractionDigits: 1 })} %`;

/**
 * Effet d'une entrée de stock sur l'entrepôt : « 83 % → 91 % ». over : la capacité serait dépassée (le service Stock
 * refusera) ; nearFull : l'entrepôt passerait au-dessus du seuil d'alerte de 90 % (permis, mais signalé).
 */
export function capacityCheck(w: WarehouseFill | undefined, added: number) {
  if (!w) return null;
  const free = Math.max(0, w.capacity_units - w.used_units);
  const after = w.used_units + Math.max(0, added);
  const rateAfter = w.capacity_units ? after / w.capacity_units : 0;
  return {
    free,
    over: added > free,
    nearFull: rateAfter > NEAR_FULL_RATE,
    text: `${w.name} : ${pct(w.fill_rate)}${added > 0 ? ` → ${pct(rateAfter)}` : ''} · ${free.toLocaleString('fr-FR')} places libres`,
  };
}
