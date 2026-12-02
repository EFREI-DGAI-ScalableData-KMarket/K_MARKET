"""Onglet Logistique : état courant lu dans le flux (Postgres), historique et expéditions lus dans le lake
(voir app/logistics.py). Les trois tables du lake sont lues en parallèle : chacune demande plusieurs allers-retours
à MinIO (journal Delta puis fichiers Parquet)."""
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from app import logistics
from app.db import connect
from app.repositories import lake

log = logging.getLogger(__name__)

LIVE_FILL = """
SELECT warehouse_id, used_units, capacity_units, fill_rate, near_full, measured_at, updated_at
FROM analytics.warehouse_fill
ORDER BY warehouse_id
"""
_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="lake")


def _live_fill() -> list[dict] | None:
    """État courant écrit par le job temps réel ; None si Postgres ne répond pas (l'onglet se rabat sur le lake)."""
    try:
        with connect() as conn:
            return conn.execute(LIVE_FILL).fetchall()
    except Exception as e:  # base arrêtée, schéma analytics pas encore migré
        log.warning("Remplissage temps réel illisible, repli sur le lake : %s", e)
        return None


def summary() -> dict:
    now = datetime.now(timezone.utc)
    since = (now.astimezone(logistics.PARIS) - timedelta(days=1)).date()     # la fenêtre de 24 h tient sur 2 jours
    fill = _pool.submit(lake.consumption, "warehouse_fill",
                        ["warehouse_id", "warehouse_name", "used_units", "capacity_units",
                         "fill_rate", "status", "measured_at", "computed_at"])
    hourly = _pool.submit(lake.consumption, "warehouse_fill_hourly",
                          ["day", "hour", "warehouse_id", "fill_rate", "computed_at"], [("day", ">=", since)])
    shipments = _pool.submit(lake.consumption, "shipments_by_status",
                             ["warehouse_id", "status", "shipments", "computed_at"])
    live = _live_fill()
    return logistics.build(live, fill.result(), hourly.result(), shipments.result(), now)
