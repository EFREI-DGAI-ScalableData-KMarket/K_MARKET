import { useState, type FormEvent } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router';
import { useQueryClient } from '@tanstack/react-query';
import { getRoles, login, logout } from '../../auth/auth';
import { GESTION, safeShopNext } from '../../app/paths';
import { Button, Notice, fieldClass } from '../../ui/ui';

/** Comptes clients créés par seed/seed.py (mot de passe : DEMO_PASSWORD). Absents du build de production. */
const DEMO_CUSTOMERS = import.meta.env.DEV
  ? ['client1@market.test', 'client2@market.test', 'client3@market.test']
  : [];

/** Connexion d'un client (rôle customer). Un compte de l'équipe est renvoyé vers l'espace staff. */
export function ShopLoginPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [params] = useSearchParams();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [staffAccount, setStaffAccount] = useState(false);
  const [pending, setPending] = useState(false);
  const next = safeShopNext(params.get('next'));

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setStaffAccount(false);
    setPending(true);
    try {
      await login(email.trim(), password);
      if (!getRoles().includes('customer')) {
        await logout();
        setStaffAccount(true);
        return;
      }
      // Le catalogue en cache a été lu sans jeton : on le relit avec la session du client.
      queryClient.clear();
      navigate(next, { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Connexion impossible.');
    } finally {
      setPending(false);
    }
  }

  return (
    <section className="mx-auto flex w-full max-w-sm flex-col gap-5 py-4">
      <div>
        <h1 className="m-0 text-[28px] font-extrabold tracking-tight">Connexion</h1>
        <p className="mt-1 text-sm text-muted">
          {next === '/panier' ? 'Connectez-vous pour passer votre commande.' : 'Accédez à votre compte client.'}
        </p>
      </div>

      <form onSubmit={onSubmit} className="flex flex-col gap-4" noValidate>
        <label className="flex flex-col gap-1.5 text-sm font-semibold">
          Email
          <input
            type="email"
            autoComplete="username"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className={fieldClass}
          />
        </label>
        <label className="flex flex-col gap-1.5 text-sm font-semibold">
          Mot de passe
          <input
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className={fieldClass}
          />
        </label>

        {error && <Notice tone="bad">{error}</Notice>}
        {staffAccount && (
          <Notice tone="warn">
            Ce compte appartient à l'équipe KMarket : connectez-vous depuis l'<Link to={GESTION}>espace staff</Link>.
          </Notice>
        )}

        <Button type="submit" variant="primary" disabled={pending || !email || !password}>
          {pending ? 'Connexion…' : 'Se connecter'}
        </Button>
      </form>

      {DEMO_CUSTOMERS.length > 0 && (
        <div className="flex flex-col gap-2 border-t border-line pt-4 text-xs text-muted">
          Comptes clients de démo (dev) :
          <div className="flex flex-wrap gap-1.5">
            {DEMO_CUSTOMERS.map((address) => (
              <button
                key={address}
                type="button"
                onClick={() => setEmail(address)}
                className="cursor-pointer rounded-lg bg-surface-2 px-2.5 py-1 font-semibold text-ink transition-opacity hover:opacity-80"
              >
                {address.split('@')[0]}
              </button>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
