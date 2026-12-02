"""Tests unitaires de la réponse de l'onglet Logistique (app/logistics.py) : sans pile ni lake.

Lancement : python -m pytest services/dashboard-service/tests/test_logistics.py
"""
import pathlib
import sys
from datetime import date, datetime, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))   # services/dashboard-service

from app import logistics  # noqa: E402

NOW = datetime(2026, 12, 2, 13, 30, tzinfo=timezone.utc)                # 14 h 30 à Paris
T = datetime(2026, 12, 2, 13, 20, tzinfo=timezone.utc)
FILL = [
    {"warehouse_id": 2, "warehouse_name": "Lille", "used_units": 46, "capacity_units": 50, "fill_rate": 0.92,
     "status": "near_full", "measured_at": T, "computed_at": T},
    {"warehouse_id": 1, "warehouse_name": "Lyon", "used_units": 69, "capacity_units": 100, "fill_rate": 0.69,
     "status": "normal", "measured_at": T, "computed_at": T},
]


def hour(day, h, wid, rate):
    return {"day": day, "hour": h, "warehouse_id": wid, "fill_rate": rate, "computed_at": T}


def test_sans_lake_no_data():
    r = logistics.build(None, None, None, NOW)
    assert r["status"] == "no_data" and r["warehouses"] == r["history"] == r["shipments"] == []
    assert r["data_as_of"] is None and r["near_full_threshold"] == 0.9


def test_entrepots_tries_et_statut_du_lake():
    r = logistics.build(FILL, [], [], NOW)
    assert r["status"] == "ok" and [w["warehouse_id"] for w in r["warehouses"]] == [1, 2]
    assert r["warehouses"][1] == {"warehouse_id": 2, "name": "Lille", "used_units": 46, "capacity_units": 50,
                                  "fill_rate": 0.92, "status": "near_full", "measured_at": T}
    assert r["data_as_of"] == T


def test_historique_24_heures_en_heure_de_paris():
    rows = [hour(date(2026, 12, 1), 14, 1, 0.50),     # 14 h hier à Paris : hors fenêtre (il y a 24 h)
            hour(date(2026, 12, 1), 15, 1, 0.55),     # 15 h hier : première heure de la fenêtre
            hour(date(2026, 12, 2), 14, 1, 0.69),     # heure en cours
            hour(date(2026, 12, 2), 9, 2, 0.90)]
    h = logistics.build(FILL, rows, [], NOW)["history"]
    assert [(x["warehouse_id"], x["hour"].isoformat(), x["fill_rate"]) for x in h] == [
        (1, "2026-12-01T15:00:00+01:00", 0.55), (1, "2026-12-02T14:00:00+01:00", 0.69),
        (2, "2026-12-02T09:00:00+01:00", 0.90)]


def test_expeditions_avec_les_zeros():
    ships = [{"warehouse_id": 1, "status": "shipped", "shipments": 3, "computed_at": T},
             {"warehouse_id": 1, "status": "preparing", "shipments": 2, "computed_at": T},
             {"warehouse_id": 3, "status": "delivered", "shipments": 1, "computed_at": T}]   # entrepôt absent de fill
    assert logistics.build(FILL, [], ships, NOW)["shipments"] == [
        {"warehouse_id": 1, "preparing": 2, "shipped": 3, "delivered": 0},
        {"warehouse_id": 2, "preparing": 0, "shipped": 0, "delivered": 0},
        {"warehouse_id": 3, "preparing": 0, "shipped": 0, "delivered": 1}]


def test_tables_secondaires_absentes():
    r = logistics.build(FILL, None, None, NOW)
    assert r["status"] == "ok" and r["history"] == [] and len(r["shipments"]) == 2
