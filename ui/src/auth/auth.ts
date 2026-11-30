/**
 * Session utilisateur (auth-api).
 *
 * - Access token (JWT, 15 min) : en mémoire seulement.
 * - Refresh token (usage unique, 30 j) : en sessionStorage, pour que la session survive
 *   au rechargement de la page (pas à la fermeture de l'onglet).
 *   Limite assumée (ADR du front) : un script injecté (XSS) pourrait le lire. Un cookie
 *   httpOnly supprimerait ce risque mais demande une modification d'auth-api.
 *
 * Le refresh est partagé : si plusieurs appels reçoivent un 401 en même temps, un seul
 * POST /auth/refresh part et tous l'attendent (le refresh token ne sert qu'une fois).
 */
import { useSyncExternalStore } from 'react';
import { GESTION_LOGIN, SHOP_LOGIN, isGestionPath } from '../app/paths';
export type Role = 'admin' | 'catalog_manager' | 'analyst' | 'logistics' | 'service_account' | 'customer';

type TokenPair = { access_token: string; refresh_token: string | null; expires_in: number };

const REFRESH_KEY = 'kmarket.refresh_token';

let token: string | null = null;
let refreshing: Promise<boolean> | null = null;
let redirecting = false;
let email: string | null = null;

/**
 * Session observable par les composants (en-tête de la boutique) : instantané recalculé
 * à chaque connexion, renouvellement ou déconnexion, puis abonnés prévenus.
 * Même mécanisme que le panier (useSyncExternalStore).
 */
export type Session = { subject: string | null; email: string | null; roles: Role[] } | null;
let snapshot: Session = null;
const listeners = new Set<() => void>();

function publish(): void {
  snapshot = token ? { subject: getSubject(), email, roles: getRoles() } : null;
  listeners.forEach((notify) => notify());
}

function subscribe(notify: () => void) {
  listeners.add(notify);
  return () => listeners.delete(notify);
}

/** Session courante, mise à jour automatiquement (null : visiteur non connecté). */
export function useSession(): Session {
  return useSyncExternalStore(subscribe, () => snapshot);
}

export function getToken(): string | null {
  return token;
}

function storeTokens(pair: TokenPair): void {
  token = pair.access_token;
  if (pair.refresh_token) sessionStorage.setItem(REFRESH_KEY, pair.refresh_token);
}

/**
 * GET /auth/me : l'email n'est pas dans le jeton
 */
async function loadProfile(): Promise<void> {
  if (!token || email) return;
  try {
    const res = await fetch('/v1/auth/me', { headers: { Authorization: `Bearer ${token}` } });
    if (!res.ok) return;
    const me: { email?: unknown } = await res.json();
    email = typeof me.email === 'string' ? me.email : null;
  } catch {
    /* réseau : on garde la session, sans email */
  }
}

function clearSession(): void {
  token = null;
  email = null;
  sessionStorage.removeItem(REFRESH_KEY);
  publish();
}



/** POST /auth/login. Lève une Error dont le message est prêt à afficher. */
export async function login(emailAddress: string, password: string): Promise<void> {
  let res: Response;
  try {
    res = await fetch('/v1/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email: emailAddress, password }),
    });
  } catch {
    throw new Error("Service d'authentification injoignable.");
  }
  if (!res.ok) {
    const message =
      res.status === 401
        ? 'Email ou mot de passe incorrect.'
        : res.status === 400
          ? 'Email ou mot de passe invalide.'
          : res.status === 429
            ? 'Trop de tentatives : réessayez dans un instant.'
            : `Connexion impossible (erreur ${res.status}).`;
    throw new Error(message);
  }
  email = null;
  storeTokens(await res.json());
  await loadProfile();
  publish();
}


/** Obtient un nouvel access token. Un seul appel réseau, même si plusieurs requêtes le demandent. */
export function refresh(): Promise<boolean> {
  refreshing ??= doRefresh().finally(() => {
    refreshing = null;
  });
  return refreshing;
}

async function doRefresh(): Promise<boolean> {
  const refreshToken = sessionStorage.getItem(REFRESH_KEY);
  if (!refreshToken) return false;
  try {
    const res = await fetch('/v1/auth/refresh', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
    if (res.status === 401) {
      clearSession(); // refresh token expiré, révoqué ou déjà utilisé
      return false;
    }
    if (!res.ok) return false; // 429, 5xx : on garde le refresh token pour un prochain essai
    storeTokens(await res.json());
    await loadProfile();
    publish();
    return true;
  } catch {
    return false; // réseau
  }
}

/** Vrai si un access token valide est disponible (en le renouvelant si besoin). Utilisé par le routeur. */
export async function ensureSession(): Promise<boolean> {
  const exp = claims().exp;
  if (token && typeof exp === 'number' && exp * 1000 > Date.now() + 10_000) return true;
  return refresh();
}

/** Révoque les refresh tokens côté serveur (au mieux) puis efface la session locale. */
export async function logout(): Promise<void> {
  if (await ensureSession()) {
    try {
      await fetch('/v1/auth/logout', { method: 'POST', headers: { Authorization: `Bearer ${token}` } });
    } catch {
      /* la session locale est effacée quoi qu'il arrive */
    }
  }
  clearSession();
}

/**
 * Session perdue en cours d'utilisation : retour à la page de connexion, puis à la page courante.
 * Dans la boutique, c'est la connexion client ; dans l'espace de gestion, celle de l'équipe.
 */
export function sessionExpired(): void {
  clearSession();
  const loginPage = isGestionPath(location.pathname) ? GESTION_LOGIN : SHOP_LOGIN;
  if (redirecting || location.pathname === loginPage) return;
  redirecting = true;
  location.assign(`${loginPage}?next=${encodeURIComponent(location.pathname + location.search)}`);
}

/** Claims du JWT, décodés sans vérification (affichage seulement : c'est l'API qui décide, 401/403). */
function claims(): { sub?: unknown; roles?: unknown; exp?: unknown } {
  if (!token) return {};
  try {
    const payload = token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
    return JSON.parse(atob(payload));
  } catch {
    return {};
  }
}

/** Rôles du claim `roles`, pour masquer une action vouée au 403. */
export function getRoles(): Role[] {
  const roles = claims().roles;
  return Array.isArray(roles) ? (roles as Role[]) : [];
}

/** Identifiant de l'utilisateur (claim `sub`). */
export function getSubject(): string | null {
  const sub = claims().sub;
  return typeof sub === 'string' ? sub : null;
}

/** Email de l'utilisateur, chargé par GET /auth/me (il n'est pas dans le jeton). */
export function getEmail(): string | null {
  return email;
}