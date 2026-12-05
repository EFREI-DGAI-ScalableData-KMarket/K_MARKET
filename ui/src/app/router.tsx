import type { ReactElement } from 'react';
import { createBrowserRouter, redirect, type LoaderFunctionArgs } from 'react-router';
import { Layout } from './Layout';
import { GESTION, GESTION_LOGIN, SHOP_LOGIN, SHOP_ORDERS, safeShopNext } from './paths';
import { ensureSession, getRoles, logout } from '../auth/auth';
import { canTab, isInternal, type Tab } from '../auth/permissions';
import { CatalogPage } from '../features/catalog/CatalogPage';
import { AccessPage } from '../features/access/AccessPage';
import { LoginPage } from '../pages/LoginPage';
import { AccessDenied } from '../pages/AccessDenied';
import { OverviewPage } from '../features/overview/OverviewPage';
import { ObservabilityPage } from '../features/observability/ObservabilityPage';
import { DataPage } from '../features/data/DataPage';
import { LogisticsPage } from '../features/logistics/LogisticsPage';
import { OrdersPage } from '../features/orders/OrdersPage';
import { ShopLayout } from '../features/shop/ShopLayout';
import { ShopHome } from '../features/shop/ShopHome';
import { ProductPage } from '../features/shop/ProductPage';
import { CartPage } from '../features/shop/CartPage';
import { ShopLoginPage } from '../features/shop/ShopLoginPage';
import { MyOrderPage, MyOrdersPage } from '../features/shop/MyOrdersPage';

/**
 * Espace de gestion : session valide (au besoin renouvelée) ET rôle de l'équipe.
 * Sans session : page de connexion. Compte client (customer) : déconnecté et renvoyé vers la connexion avec une explication.
 */
async function requireSession({ request }: LoaderFunctionArgs) {
  if (await ensureSession()) {
    if (isInternal(getRoles())) return null;
    await logout();
    throw redirect(`${GESTION_LOGIN}?reason=client`);
  }
  const url = new URL(request.url);
  throw redirect(`${GESTION_LOGIN}?next=${encodeURIComponent(url.pathname + url.search)}`);
}

/** Déjà connecté avec un compte de l'équipe : pas besoin de la page de connexion. */
async function skipIfLoggedIn() {
  return (await ensureSession()) && isInternal(getRoles()) ? redirect(GESTION) : null;
}

/**
 * Boutique : reprend la session du client s'il y en a une (refresh token en sessionStorage), sans jamais bloquer.
 * Sans refresh token, aucun appel réseau : le visiteur reste anonyme.
 */
async function restoreSession() {
  await ensureSession();
  return null;
}

/** Client déjà connecté : pas besoin de la page de connexion, retour à la page demandée. */
async function skipIfCustomer({ request }: LoaderFunctionArgs) {
  if ((await ensureSession()) && getRoles().includes('customer')) {
    throw redirect(safeShopNext(new URL(request.url).searchParams.get('next')));
  }
  return null;
}

/** Pages du compte client : connexion client obligatoire, puis retour à la page demandée. */
async function requireCustomer({ request }: LoaderFunctionArgs) {
  if ((await ensureSession()) && getRoles().includes('customer')) return null;
  const url = new URL(request.url);
  throw redirect(`${SHOP_LOGIN}?next=${encodeURIComponent(url.pathname + url.search)}`);
}

/** Onglet réservé : la page s'affiche seulement si le rôle y a droit (le lien du menu, lui, est grisé). */
function guard(tab: Tab, page: ReactElement) {
  const Guarded = () => (canTab(getRoles(), tab) ? page : <AccessDenied tab={tab} />);
  return <Guarded />;
}

export const router = createBrowserRouter([
  // Boutique publique (D9) : sans connexion ; lecture publique du catalogue (D8).
  {
    path: '/',
    element: <ShopLayout />,
    loader: restoreSession,
    HydrateFallback: () => null,
    children: [
      { index: true, element: <ShopHome /> },
      { path: 'produit/:id', element: <ProductPage /> },
      { path: 'panier', element: <CartPage /> },
      { path: SHOP_LOGIN.slice(1), element: <ShopLoginPage />, loader: skipIfCustomer },
      { path: SHOP_ORDERS.slice(1), element: <MyOrdersPage />, loader: requireCustomer },
      { path: `${SHOP_ORDERS.slice(1)}/:id`, element: <MyOrderPage />, loader: requireCustomer },
    ],
  },
  { path: GESTION_LOGIN, element: <LoginPage />, loader: skipIfLoggedIn, HydrateFallback: () => null },
  {
    path: GESTION,
    element: <Layout />,
    loader: requireSession,
    HydrateFallback: () => null,
    children: [
      { index: true, element: guard('overview', <OverviewPage />) },
      { path: 'commandes', element: guard('orders', <OrdersPage />) },
      { path: 'catalogue', element: guard('catalog', <CatalogPage />) },
      { path: 'logistique', element: guard('logistics', <LogisticsPage />) },
      { path: 'donnees', element: guard('data', <DataPage />) },
      { path: 'observabilite', element: guard('observability', <ObservabilityPage />) },
      { path: 'acces', element: guard('access', <AccessPage />) },
    ],
  },
]);