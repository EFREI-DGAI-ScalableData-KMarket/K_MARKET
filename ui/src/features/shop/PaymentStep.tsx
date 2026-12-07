import { Link } from 'react-router';
import { SHOP_ORDERS } from '../../app/paths';
import { formatCents } from '../../lib/format';
import { Button, Notice } from '../../ui/ui';
import { PAYMENT_LIMIT_CENTS, type CheckoutFailure } from './checkout';

/**
 * Étape « Paiement » du panier : un écran de paiement **simulé**, clairement présenté comme tel. Aucun numéro de
 * carte n'est demandé (un faux formulaire de carte habituerait à en saisir n'importe où). Le serveur fait tout :
 * réservation du stock, encaissement par le service Paiement de démonstration, confirmation (saga d'orders-service).
 *
 * Pendant l'attente, les trois étapes de la saga s'affichent ; après un échec, l'étape en cause est marquée et
 * les choix proposés dépendent de la cause (reason) : modifier le panier, réessayer, suivre la commande.
 */
export function PaymentStep({
  total,
  articles,
  pending,
  failure,
  onPay,
  onBack,
  onClear,
}: {
  total: number;
  articles: number;
  pending: boolean;
  failure: CheckoutFailure | null;
  onPay: () => void;
  onBack: () => void;
  onClear: () => void;
}) {
  return (
    <section className="flex max-w-xl flex-col gap-5">
      <div className="flex flex-col gap-1">
        <h1 className="m-0 text-[28px] font-extrabold tracking-tight">Paiement</h1>
        <span className="w-fit rounded-full bg-warn-bg px-3 py-1 text-xs font-bold text-warn">Paiement simulé — démonstration</span>
      </div>

      <div className="flex flex-col gap-4 rounded-[22px] border border-line bg-surface p-5">
        <div className="flex items-baseline justify-between">
          <span className="text-muted">
            {articles} article{articles > 1 ? 's' : ''}
          </span>
          <span className="text-[26px] font-extrabold tabular-nums">{formatCents(total)}</span>
        </div>
        <p className="m-0 text-sm text-muted">
          Aucune carte n'est demandée : le service Paiement de démonstration accepte les commandes jusqu'à{' '}
          {formatCents(PAYMENT_LIMIT_CENTS)} et refuse au-delà.
        </p>

        {(pending || failure) && <SagaSteps pending={pending} failure={failure} />}

        {failure ? (
          <Outcome failure={failure} total={total} pending={pending} onPay={onPay} onBack={onBack} onClear={onClear} />
        ) : (
          <div className="flex flex-wrap gap-3">
            <Button variant="primary" onClick={onPay} disabled={pending}>
              {pending ? 'Paiement en cours…' : `Payer ${formatCents(total)} (simulé)`}
            </Button>
            <Button onClick={onBack} disabled={pending}>
              ← Retour au panier
            </Button>
          </div>
        )}
      </div>
    </section>
  );
}

type StepState = 'todo' | 'running' | 'ok' | 'failed' | 'unknown';

/**
 * Les trois étapes de la saga. Le serveur les enchaîne dans une seule requête : pendant l'attente, elles sont
 * « en cours » ensemble ; l'issue dit laquelle a échoué (stock → 1, paiement → 2, inconnue → 2).
 */
function SagaSteps({ pending, failure }: { pending: boolean; failure: CheckoutFailure | null }) {
  const states: StepState[] = pending
    ? ['running', 'running', 'running']
    : failure?.reason === 'stock'
      ? ['failed', 'todo', 'todo']
      : failure?.reason === 'payment'
        ? ['ok', 'failed', 'todo']
        : ['ok', 'unknown', 'todo'];
  const labels = ['Réservation du stock', 'Paiement', 'Confirmation'];
  const icon: Record<StepState, string> = { todo: '○', running: '…', ok: '✓', failed: '✕', unknown: '?' };
  const tone: Record<StepState, string> = {
    todo: 'text-muted',
    running: 'text-ink motion-safe:animate-pulse',
    ok: 'text-ok',
    failed: 'text-bad',
    unknown: 'text-warn',
  };
  return (
    <ol className="m-0 flex list-none flex-col gap-1.5 p-0" aria-live="polite">
      {labels.map((label, i) => (
        <li key={label} className={`flex items-center gap-2 text-sm font-semibold ${tone[states[i]]}`}>
          <span aria-hidden="true" className="w-4 text-center">
            {icon[states[i]]}
          </span>
          {label}
        </li>
      ))}
    </ol>
  );
}

/** Après un échec : ce qui s'est passé, ce qui a été défait (rien débité, stock rendu), et les choix. */
function Outcome({
  failure,
  total,
  pending,
  onPay,
  onBack,
  onClear,
}: {
  failure: CheckoutFailure;
  total: number;
  pending: boolean;
  onPay: () => void;
  onBack: () => void;
  onClear: () => void;
}) {
  const over = total - PAYMENT_LIMIT_CENTS;

  if (failure.reason === 'unknown') {
    return (
      <>
        <Notice tone="warn">{failure.message}</Notice>
        <div className="flex flex-wrap gap-3">
          <Button variant="primary" onClick={onPay} disabled={pending}>
            Réessayer
          </Button>
          <Link to={SHOP_ORDERS} className="flex min-h-11 items-center px-2">
            Voir mes commandes →
          </Link>
        </div>
      </>
    );
  }

  if (failure.reason === 'payment' && over > 0) {
    return (
      <>
        <Notice tone="bad">
          Paiement refusé : le montant dépasse le plafond de {formatCents(PAYMENT_LIMIT_CENTS)} par commande. Rien n'a été
          débité et les articles ont été remis en stock. Retirez au moins {formatCents(over)} d'articles pour pouvoir payer.
        </Notice>
        <div className="flex flex-wrap gap-3">
          <Button variant="primary" onClick={onBack}>
            Modifier mon panier
          </Button>
          <Button variant="danger" onClick={onClear}>
            Vider le panier
          </Button>
        </div>
      </>
    );
  }

  if (failure.reason === 'stock') {
    return (
      <>
        <Notice tone="bad">
          {failure.message} Réduisez les quantités, en commençant par les articles pris en plusieurs exemplaires, ou retirez
          un article.
        </Notice>
        <div className="flex flex-wrap gap-3">
          <Button variant="primary" onClick={onBack}>
            Modifier mon panier
          </Button>
        </div>
      </>
    );
  }

  return (
    <>
      <Notice tone="bad">{failure.message}</Notice>
      <div className="flex flex-wrap gap-3">
        <Button variant="primary" onClick={onPay} disabled={pending}>
          Réessayer
        </Button>
        <Button onClick={onBack}>Modifier mon panier</Button>
      </div>
    </>
  );
}
