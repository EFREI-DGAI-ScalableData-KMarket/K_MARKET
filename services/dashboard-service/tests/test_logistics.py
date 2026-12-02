"""Tests unitaires de la réponse de l'onglet Logistique (app/logistics.py) : sans pile, ni flux, ni lake.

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
    r = logistics.build(None, None, None, None, NOW)
    assert r["status"] == "no_data" and r["warehouses"] == r["history"] == r["shipments"] == []
    assert r["data_as_of"] is None and r["near_full_threshold"] == 0.9
    assert r["fill_source"] is None and r["live_as_of"] is None


def test_entrepots_tries_et_statut_du_lake():
    """Flux arrêté : l'état courant vient du lake."""
    r = logistics.build(None, FILL, [], [], NOW)
    assert r["fill_source"] == "lake" and r["live_as_of"] is None
    assert r["status"] == "ok" and [w["warehouse_id"] for w in r["warehouses"]] == [1, 2]
    assert r["warehouses"][1] == {"warehouse_id": 2, "name": "Lille", "used_units": 46, "capacity_units": 50,
                                  "fill_rate": 0.92, "status": "near_full", "measured_at": T}
    assert r["data_as_of"] == T


def test_historique_24_heures_en_heure_de_paris():
    rows = [hour(date(2026, 12, 1), 14, 1, 0.50),     # 14 h hier à Paris : hors fenêtre (il y a 24 h)
            hour(date(2026, 12, 1), 15, 1, 0.55),     # 15 h hier : première heure de la fenêtre
            hour(date(2026, 12, 2), 14, 1, 0.69),     # heure en cours
            hour(date(2026, 12, 2), 9, 2, 0.90)]
    h = logistics.build(None, FILL, rows, [], NOW)["history"]
    assert [(x["warehouse_id"], x["hour"].isoformat(), x["fill_rate"]) for x in h] == [
        (1, "2026-12-01T15:00:00+01:00", 0.55), (1, "2026-12-02T14:00:00+01:00", 0.69),
        (2, "2026-12-02T09:00:00+01:00", 0.90)]


def test_expeditions_avec_les_zeros():
    ships = [{"warehouse_id": 1, "status": "shipped", "shipments": 3, "computed_at": T},
             {"warehouse_id": 1, "status": "preparing", "shipments": 2, "computed_at": T},
             {"warehouse_id": 3, "status": "delivered", "shipments": 1, "computed_at": T}]   # entrepôt absent de fill
    assert logistics.build(None, FILL, [], ships, NOW)["shipments"] == [
        {"warehouse_id": 1, "preparing": 2, "shipped": 3, "delivered": 0},
        {"warehouse_id": 2, "preparing": 0, "shipped": 0, "delivered": 0},
        {"warehouse_id": 3, "preparing": 0, "shipped": 0, "delivered": 1}]


def test_tables_secondaires_absentes():
    r = logistics.build(None, FILL, None, None, NOW)
    assert r["status"] == "ok" and r["history"] == [] and len(r["shipments"]) == 2


L = datetime(2026, 12, 2, 13, 29, tzinfo=timezone.utc)                 # une minute avant NOW
LIVE = [{"warehouse_id": 1, "used_units": 95, "capacity_units": 100, "fill_rate": 0.95, "near_full": True,
         "measured_at": L, "updated_at": L},
        {"warehouse_id": 4, "used_units": 10, "capacity_units": 40, "fill_rate": 0.25, "near_full": False,
         "measured_at": L, "updated_at": L}]


def test_le_flux_l_emporte_sur_le_lake():
    """Lyon est à 69 % au dernier passage du pipeline, à 95 % dans le flux : la carte montre 95 % et la saturation."""
    r = logistics.build(LIVE, FILL, [], [], NOW)
    assert r["status"] == "ok" and r["fill_source"] == "stream" and r["live_as_of"] == L and r["data_as_of"] == T
    by_id = {w["warehouse_id"]: w for w in r["warehouses"]}
    assert list(by_id) == [1, 2, 4]
    assert by_id[1] == {"warehouse_id": 1, "name": "Lyon", "used_units": 95, "capacity_units": 100,
                        "fill_rate": 0.95, "status": "near_full", "measured_at": L}
    assert by_id[2]["fill_rate"] == 0.92                     # absent du flux : valeur du lake
    assert by_id[4]["name"] == "Entrepôt 4"                  # pas encore dans l'export des entrepôts


def test_flux_sans_lake():
    r = logistics.build(LIVE, None, None, None, NOW)
    assert r["status"] == "ok" and [w["warehouse_id"] for w in r["warehouses"]] == [1, 4]
    assert r["data_as_of"] is None and r["shipments"] == [
        {"warehouse_id": 1, "preparing": 0, "shipped": 0, "delivered": 0},
        {"warehouse_id": 4, "preparing": 0, "shipped": 0, "delivered": 0}]


def test_heure_en_cours_prise_dans_le_flux():
    rows = [hour(date(2026, 12, 2), 13, 1, 0.60),
            hour(date(2026, 12, 2), 14, 1, 0.69),     # heure en cours, calculée par le pipeline : remplacée
            hour(date(2026, 12, 2), 14, 2, 0.92)]     # entrepôt absent du flux : gardé
    h = logistics.build(LIVE, FILL, rows, [], NOW)["history"]
    assert [(x["warehouse_id"], x["hour"].isoformat(), x["fill_rate"]) for x in h] == [
        (1, "2026-12-02T13:00:00+01:00", 0.60), (1, "2026-12-02T14:00:00+01:00", 0.95),
        (2, "2026-12-02T14:00:00+01:00", 0.92), (4, "2026-12-02T14:00:00+01:00", 0.25)]
