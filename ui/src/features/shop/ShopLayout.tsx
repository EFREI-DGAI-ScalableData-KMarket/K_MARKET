import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router';
import { useQueryClient } from '@tanstack/react-query';
import { GESTION, SHOP_LOGIN, SHOP_ORDERS } from '../../app/paths';
import { logout, useSession } from '../../auth/auth';
import { useTheme } from '../../app/theme';
import { Logo } from '../../ui/Logo';
import { cart, useCart } from './cart';

/**
 * Boutique publique : en-tête (logo, thème, compte client, panier), contenu, pied de page avec l'accès à l'espace staff.
 * Le compte n'apparaît que pour un client (rôle customer) : une session de l'équipe ouverte dans le même onglet n'est pas affichée ici.
 */
export function ShopLayout() {
  const [theme, toggleTheme] = useTheme();
  const count = useCart().reduce((n, l) => n + l.quantity, 0);
  const dark = theme === 'dark';
  const session = useSession();
  const customer = session?.roles.includes('customer') ? session : null;
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  async function onLogout() {
    await logout();
    queryClient.clear(); // le visiteur suivant ne doit pas voir les données du client
    cart.clear(); // ni son panier : il est gardé dans le navigateur (localStorage), pas dans le compte
    navigate('/', { replace: true });
  }

  // Après connexion, retour à la page où l'on était (sauf depuis la page de connexion elle-même).
  const loginHref =
    location.pathname === SHOP_LOGIN ? SHOP_LOGIN : `${SHOP_LOGIN}?next=${encodeURIComponent(location.pathname + location.search)}`;

  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-30 border-b border-line bg-surface">
        <div className="mx-auto flex max-w-[1240px] items-center gap-4 px-4 py-3 sm:px-8">
          <Link to="/" className="flex items-center gap-2.5 text-ink no-underline">
            <Logo className="size-8 shrink-0" />
            <span className="text-[22px] font-extrabold tracking-tight">KMarket</span>
            <span lang="ko" className="hidden text-xs text-muted sm:inline">케이마켓</span>
          </Link>
          <nav aria-label="Boutique" className="ml-auto flex items-center gap-1.5">
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={dark ? 'Passer en thème clair' : 'Passer en thème sombre'}
              className="flex size-11 cursor-pointer items-center justify-center rounded-full text-lg text-muted transition-colors hover:bg-surface-2 hover:text-ink"
            >
              {dark ? '☀' : '☾'}
            </button>
            {customer ? (
              <>
                <NavLink
                  to={SHOP_ORDERS}
                  className={({ isActive }) =>
                    `flex min-h-11 items-center rounded-full px-4 font-semibold no-underline transition-colors ${
                      isActive ? 'bg-surface-2 text-ink' : 'text-ink hover:bg-surface-2'
                    }`
                  }
                >
                  Mes commandes
                </NavLink>
                <span className="hidden max-w-[220px] truncate px-2 text-sm text-muted md:inline" title={customer.email ?? undefined}>
                  {customer.email ?? `Client n° ${customer.subject}`}
                </span>
                <button
                  type="button"
                  onClick={onLogout}
                  className="flex min-h-11 cursor-pointer items-center rounded-full px-4 font-semibold text-ink transition-colors hover:bg-surface-2"
                >
                  Déconnexion
                </button>
              </>
            ) : (
              <Link
                to={loginHref}
                className="flex min-h-11 items-center rounded-full px-4 font-semibold text-ink no-underline transition-colors hover:bg-surface-2"
              >
                Se connecter
              </Link>
            )}
            <NavLink
              to="/panier"
              className={({ isActive }) =>
                `flex min-h-11 items-center gap-2 rounded-full px-4 font-semibold no-underline transition-colors ${
                  isActive ? 'bg-accent text-accent-ink' : 'text-ink hover:bg-surface-2'
                }`
              }
            >
              Panier
              {count > 0 && (
                <span aria-label={`${count} article${count > 1 ? 's' : ''}`} className="flex min-w-6 items-center justify-center rounded-full bg-ink px-1.5 text-xs font-extrabold text-bg">
                  {count}
                </span>
              )}
            </NavLink>
          </nav>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1240px] flex-1 px-4 py-6 sm:px-8 sm:py-8">
        <Outlet />
      </main>

      <footer className="border-t border-line">
        <div className="mx-auto flex max-w-[1240px] flex-wrap items-center justify-between gap-2 px-4 py-4 text-xs text-muted sm:px-8">
          <span>KMarket · K-pop, K-drama et K-beauty</span>
          <Link to={GESTION} className="text-muted">
            Espace staff
          </Link>
        </div>
      </footer>
    </div>
  );
}