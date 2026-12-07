import type { Tone } from '../../ui/ui';
import type { OrderStatus } from './api';

export const ORDER_STATUS: Record<OrderStatus, { label: string; tone: Tone }> = {
  pending: { label: 'En attente', tone: 'neutral' },
  stock_reserved: { label: 'Stock réservé', tone: 'neutral' },
  paid: { label: 'Payée', tone: 'accent' },
  preparing: { label: 'En préparation', tone: 'warn' },
  shipped: { label: 'Expédiée', tone: 'info' },
  delivered: { label: 'Livrée', tone: 'ok' },
  payment_failed: { label: 'Paiement refusé', tone: 'bad' },
  cancelled: { label: 'Annulée', tone: 'neutral' },
  rejected: { label: 'Refusée (stock)', tone: 'bad' }
};

export const TONE_DOT: Record<Tone, string> = {
  ok: 'bg-ok',
  warn: 'bg-warn',
  bad: 'bg-bad',
  info: 'bg-info',
  neutral: 'bg-muted',
  accent: 'bg-accent',
};

// Miroir de OrderStatus.java pour l'affichage ; le service renvoie 409 pour les autres transitions.
const ALLOWED: Record<OrderStatus, readonly OrderStatus[]> = {
  pending: ['stock_reserved', 'payment_failed', 'cancelled', 'rejected'],
  stock_reserved: ['paid', 'payment_failed', 'cancelled'],
  paid: ['preparing', 'cancelled'],
  preparing: ['shipped'],
  shipped: ['delivered'],
  delivered: [],
  payment_failed: [],
  rejected: [],
  cancelled: [],
};

export function canTransition(from: OrderStatus, to: OrderStatus): boolean {
  return ALLOWED[from]?.includes(to) ?? false;
}

export const STEPS = [
  { status: 'paid', label: 'Payée' },
  { status: 'preparing', label: 'Préparation' },
  { status: 'shipped', label: 'Expédiée' },
  { status: 'delivered', label: 'Livrée' },
] as const;

export function stepIndex(status: OrderStatus): number | null {
  if (status === 'payment_failed' || status === 'rejected' || status === 'cancelled') return null;
  return STEPS.findIndex((s) => s.status === status);
}