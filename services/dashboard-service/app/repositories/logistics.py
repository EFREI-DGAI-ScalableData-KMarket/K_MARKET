"""Lecture des tables logistiques de la zone consumption du lake (voir app/logistics.py)."""
from datetime import datetime, timedelta, timezone

from app import logistics
from app.repositories import lake


def summary() -> dict:
    now = datetime.now(timezone.utc)
    since = (now.astimezone(logistics.PARIS) - timedelta(days=1)).date()     # la fenêtre de 24 h tient sur 2 jours
    fill = lake.consumption("warehouse_fill", ["warehouse_id", "warehouse_name", "used_units", "capacity_units",
                                               "fill_rate", "status", "measured_at", "computed_at"])
    hourly = lake.consumption("warehouse_fill_hourly", ["day", "hour", "warehouse_id", "fill_rate", "computed_at"],
                              filters=[("day", ">=", since)])
    shipments = lake.consumption("shipments_by_status", ["warehouse_id", "status", "shipments", "computed_at"])
    return logistics.build(fill, hourly, shipments, now)
