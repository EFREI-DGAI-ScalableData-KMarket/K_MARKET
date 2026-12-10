import type { ReactNode } from 'react';

// L'infobulle est portée par ce span : un bouton désactivé ne reçoit pas le survol dans tous les navigateurs.
export function Locked({ locked, reason, children }: { locked: boolean; reason: string; children: ReactNode }) {
  if (!locked) return <>{children}</>;
  return (
    <span title={reason} className="inline-flex cursor-not-allowed [&>*]:pointer-events-none">
      {children}
    </span>
  );
}