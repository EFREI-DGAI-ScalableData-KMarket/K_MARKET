/** Espace de gestion (back-office). La boutique occupe la racine du site. */
export const GESTION = '/gestion';
export const GESTION_LOGIN = `${GESTION}/connexion`;

/** Connexion des clients (rôle customer), dans la boutique. */
export const SHOP_LOGIN = '/connexion';

/** Commandes du client connecté. */
export const SHOP_ORDERS = '/mes-commandes';

/** Vrai si le chemin appartient à l'espace de gestion. */
export const isGestionPath = (path: string) => path === GESTION || path.startsWith(`${GESTION}/`);

/**
 * Retour après connexion client : un chemin de la boutique seulement.
 * Refusés (retour à l'accueil) : une adresse d'un autre site (`//site.com`, `https://…`) et l'espace de gestion.
 */
export function safeShopNext(next: string | null): string {
  if (!next || !next.startsWith('/') || next.startsWith('//') || isGestionPath(next)) return '/';
  return next;
}
