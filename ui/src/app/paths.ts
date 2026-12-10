export const GESTION = '/gestion';
export const GESTION_LOGIN = `${GESTION}/connexion`;

export const SHOP_LOGIN = '/connexion';

export const SHOP_ORDERS = '/mes-commandes';

export const isGestionPath = (path: string) => path === GESTION || path.startsWith(`${GESTION}/`);

// Refusés : une adresse d'un autre site (`//site.com`, `https://…`) et l'espace de gestion.
export function safeShopNext(next: string | null): string {
  if (!next || !next.startsWith('/') || next.startsWith('//') || isGestionPath(next)) return '/';
  return next;
}
