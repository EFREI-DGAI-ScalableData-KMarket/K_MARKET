from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")         # day et hour du lake sont en heure de Paris (règle R1)
NEAR_FULL_THRESHOLD = 0.9                # même seuil que le pipeline (status near_full au-dessus)
HISTORY_HOURS = 24


def _from_lake(r: dict) -> dict:
    return {"warehouse_id": int(r["warehouse_id"]), "name": r["warehouse_name"],
            "used_units": int(r["used_units"]), "capacity_units": int(r["capacity_units"]),
            "fill_rate": float(r["fill_rate"]), "status": r["status"], "measured_at": r["measured_at"]}


def _from_stream(r: dict, name: str) -> dict:
    return {"warehouse_id": int(r["warehouse_id"]), "name": name,
            "used_units": int(r["used_units"]), "capacity_units": int(r["capacity_units"]),
            "fill_rate": float(r["fill_rate"]), "status": "near_full" if r["near_full"] else "normal",
            "measured_at": r["measured_at"]}


def _history(hourly: list[dict], current: dict[int, float], now: datetime) -> list[dict]:
    now_hour = now.astimezone(PARIS).replace(minute=0, second=0, microsecond=0)
    start = now_hour - timedelta(hours=HISTORY_HOURS - 1)       # 24 heures, l'heure en cours comprise
    history = []
    for r in hourly:
        wid, hour = int(r["warehouse_id"]), datetime.combine(r["day"], time(int(r["hour"])), tzinfo=PARIS)
        # heure en cours : la valeur du flux remplace celle du dernier passage du pipeline
        if start <= hour <= now_hour and not (hour == now_hour and wid in current):
            history.append({"warehouse_id": wid, "hour": hour, "fill_rate": float(r["fill_rate"])})
    history += [{"warehouse_id": wid, "hour": now_hour, "fill_rate": rate} for wid, rate in current.items()]
    return sorted(history, key=lambda h: (h["warehouse_id"], h["hour"]))


def build(live: list[dict] | None, fill: list[dict] | None, hourly: list[dict] | None, now: datetime) -> dict:
    fill, hourly, live = fill or [], hourly or [], live or []
    by_id = {int(r["warehouse_id"]): _from_lake(r) for r in fill}
    for r in live:                # le flux l'emporte ; le nom vient de l'export des entrepôts (lake)
        wid = int(r["warehouse_id"])
        by_id[wid] = _from_stream(r, by_id.get(wid, {}).get("name", f"Entrepôt {wid}"))
    if not by_id:
        return {"status": "no_data", "fill_source": None, "live_as_of": None, "data_as_of": None,
                "near_full_threshold": NEAR_FULL_THRESHOLD, "warehouses": [], "history": []}

    current = {int(r["warehouse_id"]): by_id[int(r["warehouse_id"])]["fill_rate"] for r in live}
    computed = [r["computed_at"] for rows in (fill, hourly) for r in rows if r.get("computed_at")]
    return {"status": "ok", "fill_source": "stream" if live else "lake",
            "live_as_of": max((r["updated_at"] for r in live if r.get("updated_at")), default=None),
            "data_as_of": max(computed) if computed else None,
            "near_full_threshold": NEAR_FULL_THRESHOLD,
            "warehouses": [by_id[wid] for wid in sorted(by_id)],
            "history": _history(hourly, current, now)}
