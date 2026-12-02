"""Onglet Logistique : mise en forme des tables consumption du lake (fonctions pures, testées sans lake).

Tables lues (docs/lake-logistics-tables.md) : warehouse_fill, warehouse_fill_hourly, shipments_by_status,
écrites par data-pipeline/batch/logistics_pipeline.py. Le service ne recalcule rien : il trie, complète
les zéros et convertit les heures de Paris en instants.
"""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")         # day et hour du lake sont en heure de Paris (règle R1)
NEAR_FULL_THRESHOLD = 0.9                # même seuil que le pipeline (status near_full au-dessus)
HISTORY_HOURS = 24
SHIPMENT_STATUSES = ("preparing", "shipped", "delivered")


def build(fill: list[dict] | None, hourly: list[dict] | None, shipments: list[dict] | None, now: datetime) -> dict:
    """Réponse de GET /v1/dashboard/logistics. fill absent (lake injoignable, table pas encore écrite) :
    status no_data et listes vides. Une table secondaire absente donne seulement une liste vide."""
    if not fill:
        return {"status": "no_data", "data_as_of": None, "near_full_threshold": NEAR_FULL_THRESHOLD,
                "warehouses": [], "history": [], "shipments": []}
    hourly, shipments = hourly or [], shipments or []

    warehouses = [{"warehouse_id": int(r["warehouse_id"]), "name": r["warehouse_name"],
                   "used_units": int(r["used_units"]), "capacity_units": int(r["capacity_units"]),
                   "fill_rate": float(r["fill_rate"]), "status": r["status"], "measured_at": r["measured_at"]}
                  for r in sorted(fill, key=lambda r: r["warehouse_id"])]

    now_hour = now.astimezone(PARIS).replace(minute=0, second=0, microsecond=0)
    start = now_hour - timedelta(hours=HISTORY_HOURS - 1)       # 24 heures, l'heure en cours comprise
    history = []
    for r in hourly:
        local = datetime.combine(r["day"], time(int(r["hour"])), tzinfo=PARIS)
        if start <= local <= now_hour:
            history.append({"warehouse_id": int(r["warehouse_id"]), "hour": local, "fill_rate": float(r["fill_rate"])})
    history.sort(key=lambda h: (h["warehouse_id"], h["hour"]))

    counts: dict[int, dict] = {w["warehouse_id"]: dict.fromkeys(SHIPMENT_STATUSES, 0) for w in warehouses}
    for r in shipments:
        if r["status"] in SHIPMENT_STATUSES:
            counts.setdefault(int(r["warehouse_id"]), dict.fromkeys(SHIPMENT_STATUSES, 0))[r["status"]] = int(r["shipments"])
    by_warehouse = [{"warehouse_id": wid, **c} for wid, c in sorted(counts.items())]

    computed = [r["computed_at"] for rows in (fill, hourly, shipments) for r in rows if r.get("computed_at")]
    return {"status": "ok", "data_as_of": max(computed) if computed else None,
            "near_full_threshold": NEAR_FULL_THRESHOLD, "warehouses": warehouses, "history": history,
            "shipments": by_warehouse}
