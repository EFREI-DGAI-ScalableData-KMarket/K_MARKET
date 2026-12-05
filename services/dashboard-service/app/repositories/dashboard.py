"""Vue d'ensemble : aujourd'hui depuis le schéma analytics (job Spark temps réel), hier depuis le lake.

Règles des KPI, communes aux deux sources : docs/kpi-definitions.md.
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app import kpi as k
from app.db import connect
from app.repositories import lake

PARIS = ZoneInfo("Europe/Paris")

# Minuit, heure de Paris, exprimé en timestamptz : « aujourd'hui » pour l'équipe Market.
DAY_START = "(date_trunc('day', now() AT TIME ZONE 'Europe/Paris') AT TIME ZONE 'Europe/Paris')"

TODAY = f"""
SELECT COALESCE(SUM(orders_placed), 0)::bigint   AS orders,
       -- Net des commandes payées puis annulées (remboursées) : docs/kpi-definitions.md, règle R3
       COALESCE(SUM(orders_paid - orders_refunded), 0)::bigint    AS orders_paid,
       COALESCE(SUM(revenue_cents - refunded_cents), 0)::bigint   AS revenue_cents,
       COALESCE(SUM(payments_failed), 0)::bigint AS payments_failed
FROM analytics.kpi_minute
WHERE window_start >= {DAY_START}
"""

HOURLY = f"""
SELECT date_trunc('hour', window_start)  AS hour,
       SUM(orders_placed)::bigint        AS orders,
       SUM(revenue_cents - refunded_cents)::bigint AS revenue_cents
FROM analytics.kpi_minute
WHERE window_start >= {DAY_START}
GROUP BY 1
ORDER BY 1
"""

ALERTS = """
SELECT product_id, remaining_units, units_per_minute, minutes_left, raised_at
FROM analytics.stock_alerts
WHERE active
ORDER BY minutes_left
"""

# Échecs de paiement et pic de commandes en cours (spark/streaming/activity_alerts.py).
ACTIVITY_ALERTS = """
SELECT kind, observed, reference, raised_at
FROM analytics.activity_alerts
WHERE active
ORDER BY raised_at
"""

WAREHOUSES = """
SELECT warehouse_id, used_units, capacity_units, fill_rate, near_full, near_full_since, measured_at
FROM analytics.warehouse_fill
ORDER BY warehouse_id
"""

# Aujourd'hui par heure locale (Europe/Paris), nets des commandes annulées après paiement (R1, R3).
TODAY_BY_HOUR = f"""
SELECT extract(hour FROM window_start AT TIME ZONE 'Europe/Paris')::int AS hour,
       SUM(orders_placed)::bigint                   AS orders,
       SUM(orders_paid - orders_refunded)::bigint   AS orders_paid,
       SUM(revenue_cents - refunded_cents)::bigint  AS revenue_cents,
       SUM(payments_failed)::bigint                 AS payments_failed
FROM analytics.kpi_minute
WHERE window_start >= {DAY_START}
GROUP BY 1
"""

# Dernière écriture du flux, toutes tables confondues (GREATEST ignore les NULL).
DATA_AS_OF = """
SELECT GREATEST((SELECT max(updated_at) FROM analytics.kpi_minute),
                (SELECT max(updated_at) FROM analytics.demand_minute),
                (SELECT max(updated_at) FROM analytics.warehouse_fill)) AS data_as_of
"""


# Signal de vie du job (toutes les 15 s, même sans événement) : distingue « aucune vente » de « flux arrêté ».
STREAM_ALIVE_AT = "SELECT max(alive_at) AS alive_at FROM analytics.stream_heartbeat WHERE job = 'realtime'"


def _today_by_hour(conn) -> dict:
    return {r["hour"]: r for r in conn.execute(TODAY_BY_HOUR).fetchall()}


def _history_as_of(yesterday: dict | None):
    return max((r["computed_at"] for r in yesterday.values()), default=None) if yesterday else None


def _comparison(today_by_hour: dict, now: datetime) -> dict:
    """Écart avec la veille sur les heures pleines terminées (R5)."""
    if now.hour == 0:
        return {"status": "too_early", "until": None, "history_as_of": None, "kpis": None}
    yesterday = lake.sales_hourly((now - timedelta(days=1)).date())
    if yesterday is None:
        return {"status": "no_history", "until": None, "history_as_of": None, "kpis": None}
    return {"status": "ok", "until": now.replace(minute=0, second=0, microsecond=0),
            "history_as_of": _history_as_of(yesterday), "kpis": k.compare(today_by_hour, yesterday, now.hour)}


def summary() -> dict:
    now = datetime.now(PARIS)
    with connect() as conn:
        today = conn.execute(TODAY).fetchone()
        hourly = conn.execute(HOURLY).fetchall()
        alerts = conn.execute(ALERTS).fetchall()
        activity = conn.execute(ACTIVITY_ALERTS).fetchall()
        warehouses = conn.execute(WAREHOUSES).fetchall()
        data_as_of = conn.execute(DATA_AS_OF).fetchone()["data_as_of"]
        stream_alive_at = conn.execute(STREAM_ALIVE_AT).fetchone()["alive_at"]
        today_by_hour = _today_by_hour(conn)

    today["average_basket_cents"] = k.value("average_basket_cents", today)
    return {"data_as_of": data_as_of, "stream_alive_at": stream_alive_at, "today": today, "hourly": hourly,
            "stock_alerts": alerts, "activity_alerts": activity, "warehouses": warehouses,
            "comparison": _comparison(today_by_hour, now)}


def kpi_detail(name: str) -> dict:
    """Un KPI heure par heure, aujourd'hui (flux) et hier (lake), heures locales."""
    now = datetime.now(PARIS)
    with connect() as conn:
        today_by_hour = _today_by_hour(conn)
    yesterday = lake.sales_hourly((now - timedelta(days=1)).date())
    return {"kpi": name, "unit": k.UNITS.get(name, "count"),
            "history_status": "ok" if yesterday is not None else "no_history",
            "history_as_of": _history_as_of(yesterday),
            "hours": k.hours(name, today_by_hour, yesterday, now.hour)}