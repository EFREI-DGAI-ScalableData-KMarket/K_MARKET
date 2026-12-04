-- Résultats du job Spark temps réel (volet 4), lus par l'API de la Vue d'ensemble (dashboard-service).
-- S'exécute après 08_roles.sh : les rôles analytics_svc et dashboard_svc existent déjà.
-- Les GRANT sont ici, après les tables : « ON ALL TABLES » ne vise que les tables existantes.
BEGIN;

-- KPI par minute d'événement (orders.events). Une ligne par minute, réécrite à chaque lot (upsert).
CREATE TABLE IF NOT EXISTS analytics.kpi_minute (
    window_start    TIMESTAMPTZ PRIMARY KEY,
    window_end      TIMESTAMPTZ NOT NULL,
    orders_placed   INTEGER     NOT NULL CHECK (orders_placed >= 0),
    orders_paid     INTEGER     NOT NULL CHECK (orders_paid >= 0),
    revenue_cents   BIGINT      NOT NULL CHECK (revenue_cents >= 0),
    payments_failed INTEGER     NOT NULL CHECK (payments_failed >= 0),
    -- Commandes payées puis annulées (remboursées) : le net = payées − remboursées (docs/kpi-definitions.md)
    orders_refunded INTEGER     NOT NULL DEFAULT 0 CHECK (orders_refunded >= 0),
    refunded_cents  BIGINT      NOT NULL DEFAULT 0 CHECK (refunded_cents >= 0),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_kpi_minute_updated ON analytics.kpi_minute (updated_at);

-- Demande nette par produit et par minute (inventory.stock-changed : réservations − libérations).
CREATE TABLE IF NOT EXISTS analytics.demand_minute (
    window_start TIMESTAMPTZ NOT NULL,
    window_end   TIMESTAMPTZ NOT NULL,
    product_id   INTEGER     NOT NULL,
    net_units    INTEGER     NOT NULL,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (window_start, product_id)
);
CREATE INDEX IF NOT EXISTS idx_demand_minute_updated ON analytics.demand_minute (updated_at);

-- Alerte « rupture proche » : une ligne par produit, mise à jour à chaque lot.
CREATE TABLE IF NOT EXISTS analytics.stock_alerts (
    product_id       INTEGER       PRIMARY KEY,
    remaining_units  INTEGER       NOT NULL,
    units_per_minute NUMERIC(10,2) NOT NULL,
    minutes_left     NUMERIC(10,1) NOT NULL,
    active           BOOLEAN       NOT NULL,
    raised_at        TIMESTAMPTZ   NOT NULL DEFAULT now(),   -- début de l'alerte en cours
    updated_at       TIMESTAMPTZ   NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_stock_alerts_active ON analytics.stock_alerts (minutes_left) WHERE active;

-- Remplissage de chaque entrepôt : dernier état connu (inventory.stock-changed), alerte au-dessus de 90 %.
CREATE TABLE IF NOT EXISTS analytics.warehouse_fill (
    warehouse_id    INTEGER      PRIMARY KEY,
    used_units      INTEGER      NOT NULL,
    capacity_units  INTEGER      NOT NULL CHECK (capacity_units > 0),
    fill_rate       NUMERIC(5,4) NOT NULL,          -- de 0 à 1
    near_full       BOOLEAN      NOT NULL,          -- fill_rate > 0,90
    measured_at     TIMESTAMPTZ  NOT NULL,          -- heure de l'événement le plus récent pris en compte
    near_full_since TIMESTAMPTZ,                    -- début de la saturation en cours ; NULL si normal
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- Signal de vie du job temps réel, écrit toutes les 15 s même sans événement : l'écran distingue « aucune vente »
-- (flux actif, rien à compter) de « flux arrêté » (plus de signal). Une ligne par job.
CREATE TABLE IF NOT EXISTS analytics.stream_heartbeat (
    job      TEXT        PRIMARY KEY,
    alive_at TIMESTAMPTZ NOT NULL
);

-- Alertes d'activité (Vue d'ensemble) : échecs de paiement et pic de commandes, une ligne par type.
-- Le job relit kpi_minute (5 dernières minutes, heure d'avant) : règles dans spark/streaming/activity_alerts.py.
CREATE TABLE IF NOT EXISTS analytics.activity_alerts (
    kind       TEXT          PRIMARY KEY CHECK (kind IN ('payment_failures', 'order_spike')),
    active     BOOLEAN       NOT NULL,
    observed   INTEGER       NOT NULL CHECK (observed >= 0),   -- refus ou commandes sur 5 min
    reference  NUMERIC(10,1) NOT NULL,                         -- % de refus, ou moyenne par 5 min de l'heure d'avant
    raised_at  TIMESTAMPTZ   NOT NULL DEFAULT now(),           -- début de l'alerte en cours
    updated_at TIMESTAMPTZ   NOT NULL DEFAULT now()
);

-- Moindre privilège : le job Spark écrit (sans DELETE ni création de table), l'API ne fait que lire.
GRANT USAGE ON SCHEMA analytics TO analytics_svc, dashboard_svc;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA analytics TO analytics_svc;
GRANT SELECT ON ALL TABLES IN SCHEMA analytics TO dashboard_svc;

COMMIT;