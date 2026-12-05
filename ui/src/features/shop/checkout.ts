import { useMutation, useQueryClient } from '@tanstack/react-query';
import { ApiError, http } from '../../api/http';
import type { Order } from '../orders/api';
import type { CartLine } from './cart';

/**
 * Passage de commande (POST /v1/orders) et clé d'idempotence.
 *
 * Une tentative = un contenu de panier. Sa clé (`Idempotency-Key`, un UUID) est gardée tant que
 * l'issue est inconnue (réseau coupé, 5xx, 429) : renvoyer la même clé fait reprendre la saga
 * côté serveur au lieu de créer une seconde commande ou de débiter deux fois.
 * Elle est oubliée dès que l'issue est connue (payée, refusée…) : la tentative suivante en reçoit une neuve.
 * Si le panier change, la clé change aussi (même clé + autre contenu = 409 côté serveur).
 * Stockée en sessionStorage : un rechargement de page pendant un nouvel essai garde la même clé.
 */
const KEY = 'kmarket.checkout_attempt';

type Attempt = { signature: string; key: string };

/** Empreinte de la tentative : client + lignes triées (l'ordre des lignes ne compte pas, comme côté serveur). */
function signature(customerId: number, lines: CartLine[]): string {
  const sorted = [...lines].sort((a, b) => a.product_id - b.product_id);
  return `${customerId}|${sorted.map((l) => `${l.product_id}:${l.quantity}`).join(',')}`;
}

/** UUID v4. crypto.randomUUID n'existe qu'en contexte sécurisé (https, localhost) : repli sur getRandomValues sinon. */
function uuid(): string {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40; // version 4
  b[8] = (b[8] & 0x3f) | 0x80; // variante RFC 4122
  const h = [...b].map((x) => x.toString(16).padStart(2, '0')).join('');
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

/** Clé de la tentative en cours pour ce panier, ou une nouvelle si le panier a changé. */
export function attemptKey(customerId: number, lines: CartLine[]): string {
  const sig = signature(customerId, lines);
  try {
    const saved: Partial<Attempt> = JSON.parse(sessionStorage.getItem(KEY) ?? '{}');
    if (saved.signature === sig && typeof saved.key === 'string') return saved.key;
  } catch {
    /* valeur illisible : nouvelle clé */
  }
  const attempt: Attempt = { signature: sig, key: uuid() };
  try {
    sessionStorage.setItem(KEY, JSON.stringify(attempt));
  } catch {
    /* stockage indisponible : la clé vit le temps de la page */
  }
  return attempt.key;
}

function endAttempt(): void {
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    /* rien à faire */
  }
}

/**
 * Issue inconnue : la commande a peut-être été créée (ou payée) côté serveur.
 * On garde la clé pour que le nouvel essai reprenne la même commande.
 */
function outcomeUnknown(err: unknown): boolean {
  if (!(err instanceof ApiError)) return true; // réseau : fetch a échoué avant la réponse
  if (err.status >= 500 || err.status === 429 || err.status === 401) return true;
  // 409 « clé déjà utilisée » (double envoi simultané) : même commande, on garde la clé.
  return err.status === 409 && err.code === 'CONFLICT';
}

/**
 * Plafond du service Paiement de démonstration : il refuse tout encaissement au-dessus de 200 €
 * (règle du sujet, `payment.limit-cents`). Sert à prévenir le client avant de payer et à expliquer le refus.
 */
export const PAYMENT_LIMIT_CENTS = 20_000;

/**
 * Étape de la saga qui a échoué, pour choisir le message et les choix proposés :
 * stock (réservation refusée), payment (encaissement refusé, stock rendu), unknown (issue inconnue : la
 * commande sera terminée par un rejeu ou par la réconciliation du serveur), other (autre refus).
 */
export type FailureReason = 'stock' | 'payment' | 'unknown' | 'other';

/** Issue d'une commande, à afficher au client. */
export type CheckoutFailure = { ok: false; message: string; retry: boolean; reason: FailureReason };
export type CheckoutResult = { ok: true; order: Order } | CheckoutFailure;

/** Message d'un refus définitif renvoyé en 201 lors d'un rejeu (la saga avait déjà conclu). */
function refusedOrder(order: Order): CheckoutResult | null {
  if (order.status === 'rejected') return { ok: false, retry: false, reason: 'stock', message: MESSAGES.INSUFFICIENT_STOCK };
  if (order.status === 'payment_failed') return { ok: false, retry: false, reason: 'payment', message: MESSAGES.PAYMENT_FAILED };
  return null;
}

const MESSAGES = {
  INSUFFICIENT_STOCK: "Stock insuffisant pour un des articles : la commande n'a pas été passée et rien n'a été débité.",
  PAYMENT_FAILED: "Paiement refusé : la commande n'a pas abouti, rien n'a été débité et les articles ont été remis en stock.",
  STOCK_COMMIT_FAILED: 'Un problème est survenu après le paiement : votre paiement a été remboursé.',
  UNPROCESSABLE: "Un article de votre panier n'est plus disponible : retirez-le puis réessayez.",
  UNKNOWN:
    "Nous n'avons pas encore la réponse du paiement. Rien ne sera débité deux fois : réessayez, ou retrouvez le résultat dans « Mes commandes » d'ici quelques minutes.",
} as const;

const REASONS: Partial<Record<string, FailureReason>> = { INSUFFICIENT_STOCK: 'stock', UNPROCESSABLE: 'stock', PAYMENT_FAILED: 'payment' };

export function errorResult(err: unknown): CheckoutFailure {
  if (outcomeUnknown(err)) return { ok: false, retry: true, reason: 'unknown', message: MESSAGES.UNKNOWN };
  const code = err instanceof ApiError ? err.code : '';
  const message =
    code in MESSAGES ? MESSAGES[code as keyof typeof MESSAGES] : err instanceof Error ? err.message : 'Commande impossible.';
  return { ok: false, retry: false, reason: REASONS[code] ?? 'other', message };
}

/**
 * POST /v1/orders : le serveur fixe les prix (Catalogue), réserve le stock puis encaisse le paiement (saga).
 * Ne lève jamais : renvoie un CheckoutResult, que la page affiche.
 */
export function usePlaceOrder() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ customerId, lines }: { customerId: number; lines: CartLine[] }): Promise<CheckoutResult> => {
      const key = attemptKey(customerId, lines);
      try {
        const order = await http<Order>('/v1/orders', {
          method: 'POST',
          headers: { 'Idempotency-Key': key },
          body: JSON.stringify({
            customer_id: customerId,
            items: lines.map((l) => ({ product_id: l.product_id, quantity: l.quantity })),
          }),
        });
        // Saga pas encore conclue (ne devrait pas arriver en 201) : même traitement qu'une issue inconnue.
        if (order.status === 'pending' || order.status === 'stock_reserved') {
          return { ok: false, retry: true, reason: 'unknown', message: MESSAGES.UNKNOWN };
        }
        endAttempt();
        return refusedOrder(order) ?? { ok: true, order };
      } catch (err) {
        if (!outcomeUnknown(err)) endAttempt();
        return errorResult(err);
      }
    },
    onSettled: () => qc.invalidateQueries({ queryKey: ['orders'] }),
  });
}
