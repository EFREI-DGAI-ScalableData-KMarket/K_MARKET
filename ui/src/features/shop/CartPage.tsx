import { useState } from 'react';
import { Link } from 'react-router';
import { SHOP_LOGIN, SHOP_ORDERS } from '../../app/paths';
import { useSession } from '../../auth/auth';
import { formatCents } from '../../lib/format';
import { Button, Notice, fieldClass } from '../../ui/ui';
import { useProductsByIds } from '../catalog/api';
import type { Order } from '../orders/api';
import { MAX_QUANTITY, cart, useCart } from './cart';
import { PAYMENT_LIMIT_CENTS, usePlaceOrder, type CheckoutFailure } from './checkout';
import { PaymentStep } from './PaymentStep';

/**
 * Panier : prix et noms relus au catalogue (un produit archivé depuis devient « indisponible »).
 * Commander demande un compte client ; le total affiché est indicatif, le serveur recalcule les prix.
 * Deux étapes : le panier, puis l'écran de paiement simulé (PaymentStep), qui montre la saga et ses issues.
 */
export function CartPage() {
  const lines = useCart();
  const session = useSession();
  const customerId = session?.roles.includes('customer') ? Number(session.subject) : null;
  const placeOrder = usePlaceOrder();
  const [result, setResult] = useState<CheckoutFailure | null>(null);
  const [placed, setPlaced] = useState<Order | null>(null);
  const [stage, setStage] = useState<'cart' | 'payment'>('cart');
  const [confirmClear, setConfirmClear] = useState(false);
  const products = useProductsByIds(lines.map((l) => l.product_id));
  const byId = new Map(products.data?.map((p) => [p.product_id, p]));
  const loaded = lines.length === 0 || products.isSuccess;

  const rows = lines.map((line) => {
    const p = byId.get(line.product_id);
    return { line, product: p && p.status === 'active' ? p : undefined };
  });
  const total = rows.reduce((sum, r) => sum + (r.product ? r.product.price_cents * r.line.quantity : 0), 0);
  const articles = rows.reduce((n, r) => n + (r.product ? r.line.quantity : 0), 0);
  const unavailable = loaded && rows.some((r) => !r.product);
  const overLimit = total - PAYMENT_LIMIT_CENTS;

  function backToCart() {
    setStage('cart');
    setResult(null);
  }

  function clearCart() {
    cart.clear();
    setResult(null);
    setStage('cart');
    setConfirmClear(false);
  }

  async function onOrder() {
    if (customerId === null || !Number.isInteger(customerId)) return;
    setResult(null);
    const res = await placeOrder.mutateAsync({ customerId, lines });
    if (res.ok) {
      cart.clear();
      setPlaced(res.order);
    } else {
      setResult(res);
    }
  }

  if (placed) {
    return (
      <section className="flex max-w-xl flex-col items-start gap-3">
        <h1 className="m-0 text-[28px] font-extrabold tracking-tight">Merci pour votre commande !</h1>
        <Notice tone="ok">
          Commande n° {placed.id} payée : {formatCents(placed.total_cents)}. Vous pouvez suivre sa préparation et sa livraison.
        </Notice>
        <div className="flex flex-wrap gap-4">
          <Link to={`${SHOP_ORDERS}/${placed.id}`}>Suivre ma commande →</Link>
          <Link to="/">← Continuer mes achats</Link>
        </div>
      </section>
    );
  }

  if (stage === 'payment' && lines.length > 0) {
    return (
      <PaymentStep
        total={total}
        articles={articles}
        pending={placeOrder.isPending}
        failure={result}
        onPay={onOrder}
        onBack={backToCart}
        onClear={clearCart}
      />
    );
  }

  if (lines.length === 0) {
    return (
      <section className="flex flex-col items-start gap-3">
        <h1 className="m-0 text-[28px] font-extrabold">Votre panier est vide</h1>
        <Link to="/">← Découvrir la boutique</Link>
      </section>
    );
  }

  return (
    <section className="flex flex-col gap-5">
      <h1 className="m-0 text-[28px] font-extrabold tracking-tight">Panier</h1>
      {products.error && <Notice tone="bad">{products.error.message}</Notice>}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[1fr_340px]">
        <ul className="m-0 flex list-none flex-col gap-3 p-0">
          {rows.map(({ line, product: p }) => (
            <li key={line.product_id} className="flex items-center gap-4 rounded-[22px] border border-line bg-surface p-4">
              {p ? (
                <>
                  <Link to={`/produit/${p.product_id}`} className="shrink-0">
                    <img src={p.image_url} alt="" className="size-20 rounded-xl bg-surface-2 object-cover" />
                  </Link>
                  <div className="flex min-w-0 flex-1 flex-col gap-1">
                    <Link to={`/produit/${p.product_id}`} className="truncate font-bold text-ink no-underline hover:underline">
                      {p.name}
                    </Link>
                    <span className="text-sm text-muted tabular-nums">{formatCents(p.price_cents)} l'unité</span>
                  </div>
                  <div className="w-[76px] shrink-0">
                    <select
                      aria-label={`Quantité de ${p.name}`}
                      className={fieldClass}
                      value={line.quantity}
                      onChange={(e) => cart.setQuantity(line.product_id, Number(e.target.value))}
                    >
                      {Array.from({ length: MAX_QUANTITY }, (_, i) => i + 1).map((n) => (
                        <option key={n} value={n}>
                          {n}
                        </option>
                      ))}
                    </select>
                  </div>
                  <span className="w-[90px] text-right font-extrabold tabular-nums">{formatCents(p.price_cents * line.quantity)}</span>
                </>
              ) : (
                <span className="flex-1 text-muted">{loaded ? 'Produit indisponible' : 'Chargement…'}</span>
              )}
              <Button variant="danger" className="min-h-9 px-3 text-sm" onClick={() => cart.remove(line.product_id)} aria-label="Retirer du panier">
                ✕
              </Button>
            </li>
          ))}
        </ul>

        <aside className="flex h-fit flex-col gap-4 rounded-[22px] border border-line bg-surface p-5">
          <div className="flex items-baseline justify-between">
            <span className="text-muted">
              {articles} article{articles > 1 ? 's' : ''}
            </span>
            <span className="text-[26px] font-extrabold tabular-nums">{formatCents(total)}</span>
          </div>
          {overLimit > 0 && (
            <Notice tone="warn">
              Le paiement est plafonné à {formatCents(PAYMENT_LIMIT_CENTS)} par commande : retirez {formatCents(overLimit)} d'articles
              pour qu'il soit accepté.
            </Notice>
          )}
          {unavailable && <Notice tone="warn">Retirez les articles indisponibles pour commander.</Notice>}

          {customerId === null ? (
            <Link
              to={`${SHOP_LOGIN}?next=${encodeURIComponent('/panier')}`}
              className="flex min-h-11 items-center justify-center rounded-full bg-accent px-4 font-semibold text-accent-ink no-underline"
            >
              Se connecter pour commander
            </Link>
          ) : (
            <Button variant="primary" onClick={() => setStage('payment')} disabled={!loaded || unavailable || articles === 0}>
              Passer au paiement
            </Button>
          )}
          {confirmClear ? (
            <div className="flex items-center justify-between gap-2 text-sm">
              <span className="text-muted">Vider tout le panier ?</span>
              <span className="flex gap-2">
                <Button variant="danger" className="min-h-9 px-3 text-sm" onClick={clearCart}>
                  Oui, vider
                </Button>
                <Button className="min-h-9 px-3 text-sm" onClick={() => setConfirmClear(false)}>
                  Annuler
                </Button>
              </span>
            </div>
          ) : (
            <Button className="min-h-9 text-sm" onClick={() => setConfirmClear(true)}>
              Vider le panier
            </Button>
          )}
          <p className="m-0 text-xs text-muted">
            Le prix final est confirmé par nos services au moment de la commande. Votre panier est gardé sur cet appareil.
          </p>
        </aside>
      </div>
    </section>
  );
}