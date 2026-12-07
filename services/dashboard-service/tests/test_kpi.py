"""Tests unitaires des calculs de KPI (app/kpi.py) : sans pile, sans base, sans lake.

Lancement : make test-dashboard (avec les tests d'intégration) ou python -m pytest services/dashboard-service/tests/test_kpi.py
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))   # services/dashboard-service

from app import kpi  # noqa: E402


def row(orders, paid, revenue, failed=0):
    return {"orders": orders, "orders_paid": paid, "revenue_cents": revenue, "payments_failed": failed}


TODAY = {9: row(10, 8, 80_000), 10: row(12, 10, 110_000, 1), 14: row(5, 5, 60_000)}   # 14 h = heure en cours
YESTERDAY = {9: row(8, 8, 64_000), 10: row(10, 9, 99_000), 14: row(20, 20, 300_000)}


def test_comparaison_sur_les_heures_pleines_seulement():
    c = kpi.compare(TODAY, YESTERDAY, until_hour=14)        # [0 h, 14 h[ : l'heure en cours n'entre pas
    assert c["orders"] == {"today": 22, "yesterday": 18, "change_pct": 22.2}
    assert c["revenue_cents"] == {"today": 190_000, "yesterday": 163_000, "change_pct": 16.6}
    assert c["payments_failed"]["change_pct"] is None        # hier = 0 : pas de pourcentage


def test_panier_moyen_calcule_sur_les_sommes():
    c = kpi.compare(TODAY, YESTERDAY, until_hour=14)
    # 190 000 / 18 = 10 556, et non la moyenne des paniers horaires (10 000 et 11 000 → 10 500)
    assert c["average_basket_cents"]["today"] == 10_556
    assert c["average_basket_cents"]["yesterday"] == round(163_000 / 17)


def test_panier_moyen_sans_commande_payee():
    assert kpi.value("average_basket_cents", row(3, 0, 0)) is None


def test_heures_absentes_et_heures_a_venir():
    h = kpi.hours("orders", TODAY, YESTERDAY, current_hour=14)
    assert len(h) == 24 and [x["hour"] for x in h] == list(range(24))
    assert h[3] == {"hour": 3, "today": 0, "yesterday": 0}        # heure passée sans commande
    assert h[14]["today"] == 5                                      # heure en cours, partielle
    assert h[15]["today"] is None and h[15]["yesterday"] == 0       # heure à venir


def test_sans_historique():
    h = kpi.hours("revenue_cents", TODAY, None, current_hour=14)
    assert all(x["yesterday"] is None for x in h)
    assert kpi.UNITS.get("revenue_cents") == "cents" and kpi.UNITS.get("orders", "count") == "count"
