import { useEffect } from 'react';
import { Button } from '../../ui/ui';
import { StockByWarehouse } from '../catalog/parts';

/**
 * Panneau latéral pour réapprovisionner un produit sans quitter l'onglet : son stock entrepôt par entrepôt, avec
 * « Ajuster » (réception de marchandise) et « Ajouter dans un entrepôt ». Même présentation que le détail d'une commande.
 */
export function ProductStockPanel({ productId, name, onClose }: { productId: number; name: string; onClose: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      // Échap dans une boîte de dialogue d'ajustement ferme d'abord celle-ci (elle arrête l'événement).
      if (e.key === 'Escape' && !document.querySelector('dialog[open]')) onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-40 flex justify-end">
      <button type="button" aria-label="Fermer" tabIndex={-1} onClick={onClose} className="absolute inset-0 cursor-default bg-ink/30" />
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={`Stock de ${name}`}
        className="relative flex h-full w-full max-w-[480px] flex-col gap-5 overflow-y-auto border-l border-line bg-surface p-6 shadow-xl"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex flex-col gap-1">
            <h2 className="m-0 text-[22px] font-extrabold">{name}</h2>
            <span className="text-sm text-muted">Produit #{productId} · stock par entrepôt</span>
          </div>
          <Button autoFocus onClick={onClose} aria-label="Fermer" className="min-h-9 px-3">
            ✕
          </Button>
        </div>
        <p className="m-0 text-sm text-muted">
          Réception de marchandise : « Ajuster » fixe la nouvelle quantité d'un entrepôt. Un entrepôt plein refuse l'entrée ;
          au-dessus de 90 %, elle est permise mais signalée.
        </p>
        <StockByWarehouse productId={productId} />
      </aside>
    </div>
  );
}
