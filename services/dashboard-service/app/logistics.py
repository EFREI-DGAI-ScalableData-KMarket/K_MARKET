"""Onglet Logistique : mise en forme (fonctions pures, testées sans base ni lake).

Deux sources, comme le reste du tableau de bord (architecture Lambda) :
- état courant des entrepôts : analytics.warehouse_fill, écrit par le job temps réel (Kafka → Spark → Postgres,
  quelques secondes ; cible du sujet pour logistics : p95 < 5 s). À défaut (flux arrêté), consumption/warehouse_fill ;
- historique sur 24 h et expéditions par statut : tables consumption du lake (docs/lake-logistics-tables.md),
  recalculées toutes les 10 min par data-pipeline/batch/logistics_pipeline.py.
L'heure en cours de la courbe prend la valeur du flux : la courbe finit sur le chiffre de la carte.
Le service ne recalcule rien : il trie, complète les zéros et convertit les heures de Paris en instants.
"""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")         # day et hour du lake sont en heure de Paris (règle R1)
NEAR_FULL_THRESHOLD = 0.9                # même seuil que le pipeline (status near_full au-dessus)
HISTORY_HOURS = 24
SHIPMENT_STATUSES = ("preparing", "shipped", "delivered")


def build(live: list[dict] | None, fill: list[dict] | None, hourly: list[dict] | None,
          shipments: list[dict] | None, now: datetime) -> dict:
    """Réponse de GET /v1/dashboard/logistics. live : lignes de analytics.warehouse_fill (None ou vide si le flux
    n'a rien écrit) ; pour un entrepôt présent des deux côtés, le flux l'emporte. Ni flux ni lake : status no_data
    et listes vides. Une table du lake absente donne seulement une liste vide."""
    fill, hourly, shipments, live = fill or [], hourly or [], shipments or [], live or []
    by_id = {int(r["warehouse_id"]): {
        "warehouse_id": int(r["warehouse_id"]), "name": r["warehouse_name"], "used_units": int(r["used_units"]),
        "capacity_units": int(r["capacity_units"]), "fill_rate": float(r["fill_rate"]), "status": r["status"],
        "measured_at": r["measured_at"]} for r in fill}
    for r in live:                # le flux l'emporte ; le nom vient de l'export des entrepôts (lake)
        wid = int(r["warehouse_id"])
        by_id[wid] = {"warehouse_id": wid, "name": by_id.get(wid, {}).get("name", f"Entrepôt {wid}"),
                      "used_units": int(r["used_units"]), "capacity_units": int(r["capacity_units"]),
                      "fill_rate": float(r["fill_rate"]), "status": "near_full" if r["near_full"] else "normal",
                      "measured_at": r["measured_at"]}
    if not by_id:
        return {"status": "no_data", "fill_source": None, "live_as_of": None, "data_as_of": None,
                "near_full_threshold": NEAR_FULL_THRESHOLD, "warehouses": [], "history": [], "shipments": []}
    warehouses = [by_id[wid] for wid in sorted(by_id)]
    source = "stream" if live else "lake"

    now_hour = now.astimezone(PARIS).replace(minute=0, second=0, microsecond=0)
    start = now_hour - timedelta(hours=HISTORY_HOURS - 1)       # 24 heures, l'heure en cours comprise
    history = []
    for r in hourly:
        local = datetime.combine(r["day"], time(int(r["hour"])), tzinfo=PARIS)
        if start <= local <= now_hour:
            history.append({"warehouse_id": int(r["warehouse_id"]), "hour": local, "fill_rate": float(r["fill_rate"])})
    if live:                     # heure en cours : la valeur du flux remplace celle du dernier passage du pipeline
        current = {int(r["warehouse_id"]): by_id[int(r["warehouse_id"])]["fill_rate"] for r in live}
        history = [h for h in history if not (h["hour"] == now_hour and h["warehouse_id"] in current)]
        history += [{"warehouse_id": wid, "hour": now_hour, "fill_rate": rate} for wid, rate in current.items()]
    history.sort(key=lambda h: (h["warehouse_id"], h["hour"]))

    counts: dict[int, dict] = {w["warehouse_id"]: dict.fromkeys(SHIPMENT_STATUSES, 0) for w in warehouses}
    for r in shipments:
        if r["status"] in SHIPMENT_STATUSES:
            counts.setdefault(int(r["warehouse_id"]), dict.fromkeys(SHIPMENT_STATUSES, 0))[r["status"]] = int(r["shipments"])
    by_warehouse = [{"warehouse_id": wid, **c} for wid, c in sorted(counts.items())]

    computed = [r["computed_at"] for rows in (fill, hourly, shipments) for r in rows if r.get("computed_at")]
    live_as_of = max((r["updated_at"] for r in live if r.get("updated_at")), default=None)
    return {"status": "ok", "fill_source": source, "live_as_of": live_as_of,
            "data_as_of": max(computed) if computed else None,
            "near_full_threshold": NEAR_FULL_THRESHOLD, "warehouses": warehouses, "history": history,
            "shipments": by_warehouse}
