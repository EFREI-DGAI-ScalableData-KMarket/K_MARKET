"""Règles des alertes d'activité (spark/streaming/activity_alerts.py), sans Spark ni base.

Lancement : make test-spark, ou python3 spark/tests/test_activity_alerts.py (aucune dépendance).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "streaming"))
from activity_alerts import decide  # noqa: E402


def alerts(placed, paid, failed, per_window):
    return {kind: (active, observed, reference) for kind, active, observed, reference in decide(placed, paid, failed, per_window)}


def test_paiements():
    # 3 refus sur 10 tentatives (30 %) : alerte.
    assert alerts(10, 7, 3, 10)["payment_failures"] == (True, 3, 30.0)
    # 2 refus seulement : pas d'alerte, même à 100 %.
    assert alerts(2, 0, 2, 10)["payment_failures"][0] is False
    # 3 refus sur 100 tentatives (3 %) : pas d'alerte.
    assert alerts(100, 97, 3, 100)["payment_failures"][0] is False
    # Aucune tentative : taux 0, pas de division par zéro.
    assert alerts(0, 0, 0, 0)["payment_failures"] == (False, 0, 0.0)


def test_pic():
    # 60 commandes en 5 min contre 10 en moyenne : pic.
    assert alerts(60, 60, 0, 10)["order_spike"] == (True, 60, 10.0)
    # 25 commandes contre 10 : moins de 3 fois la moyenne, pas de pic.
    assert alerts(25, 25, 0, 10)["order_spike"][0] is False
    # Heure calme puis 20 commandes : pic.
    assert alerts(20, 20, 0, 0)["order_spike"][0] is True
    # 19 commandes seulement : sous le minimum, pas de pic.
    assert alerts(19, 19, 0, 0)["order_spike"][0] is False


if __name__ == "__main__":
    test_paiements()
    test_pic()
    print("test_activity_alerts : OK")
