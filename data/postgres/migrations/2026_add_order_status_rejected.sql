-- Migration : ajoute le statut 'rejected' à orders.orders sur une base déjà initialisée.
--
-- 'rejected' = commande refusée à la réservation du stock (stock insuffisant), avant tout
-- paiement. Distinct de 'payment_failed' (paiement tenté puis échoué).
--
--   make migrate-order-status-rejected   (ou `make migrate` ; exécutée aussi par `make up`)
--
-- Équivaut à, sans Make :
--   docker compose exec -T postgres psql -U postgres -d kmarket < data/postgres/migrations/2026_add_order_status_rejected.sql
--
-- Idempotente : recrée la contrainte CHECK avec la liste complète des statuts.

BEGIN;

-- Une table utilisée en continu (relais, services) peut retenir un verrou : échouer au bout de 10 s avec un
-- message clair plutôt qu'attendre sans fin. Arrêter alors le service concerné et relancer la migration.
SET LOCAL lock_timeout = '10s';
ALTER TABLE orders.orders DROP CONSTRAINT IF EXISTS orders_status_check;

ALTER TABLE orders.orders ADD CONSTRAINT orders_status_check CHECK (status IN (
    'pending',
    'stock_reserved',
    'paid',
    'preparing',
    'shipped',
    'delivered',
    'payment_failed',
    'cancelled',
    'rejected'
));

COMMIT;
