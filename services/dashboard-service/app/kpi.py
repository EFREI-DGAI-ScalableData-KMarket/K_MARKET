"""Calculs des KPI à partir de lignes horaires, communs à aujourd'hui (flux) et à hier (lake).

Module pur (aucune base, aucun réseau) : testé seul dans tests/test_kpi.py.
Règles : docs/kpi-definitions.md (R1 fuseau, R3 net des commandes annulées après paiement, R5 heures pleines).
Une ligne horaire = {"orders", "orders_paid", "revenue_cents", "payments_failed"}, déjà nettes.
"""
BASE = ("orders", "orders_paid", "revenue_cents", "payments_failed")
KPIS = ("orders", "orders_paid", "revenue_cents", "average_basket_cents", "payments_failed")
UNITS = {"revenue_cents": "cents", "average_basket_cents": "cents"}   # les autres : "count"


def total(rows) -> dict:
    """Somme des compteurs de base sur plusieurs heures (rows est parcouru une fois par compteur : liste)."""
    rows = list(rows)
    return {k: sum(int(r[k]) for r in rows) for k in BASE}


def value(kpi: str, sums: dict) -> int | None:
    """Valeur d'un KPI à partir de sommes. Panier moyen = CA ÷ commandes payées, jamais une moyenne de moyennes."""
    if kpi == "average_basket_cents":
        return round(sums["revenue_cents"] / sums["orders_paid"]) if sums["orders_paid"] else None
    return sums[kpi]


def change_pct(today: int | None, yesterday: int | None) -> float | None:
    """Écart en %, arrondi à 0,1 ; None si une valeur manque ou si hier vaut 0 (division impossible)."""
    if today is None or not yesterday:
        return None
    return round((today - yesterday) / yesterday * 100, 1)


def compare(today_by_hour: dict, yesterday_by_hour: dict, until_hour: int) -> dict:
    """Écart avec la veille sur les heures pleines [0, until_hour[ des deux jours (R5).

    today_by_hour / yesterday_by_hour : {heure locale: ligne}. Une heure absente = aucune commande.
    """
    t = total(r for h, r in today_by_hour.items() if h < until_hour)
    y = total(r for h, r in yesterday_by_hour.items() if h < until_hour)
    out = {}
    for kpi in KPIS:
        tv, yv = value(kpi, t), value(kpi, y)
        out[kpi] = {"today": tv, "yesterday": yv, "change_pct": change_pct(tv, yv)}
    return out


def hours(kpi: str, today_by_hour: dict, yesterday_by_hour: dict | None, current_hour: int) -> list[dict]:
    """Les 24 heures locales d'un KPI : aujourd'hui (None après l'heure en cours), hier (None sans historique)."""
    zero = dict.fromkeys(BASE, 0)
    out = []
    for h in range(24):
        today = value(kpi, today_by_hour.get(h, zero)) if h <= current_hour else None
        yesterday = value(kpi, yesterday_by_hour.get(h, zero)) if yesterday_by_hour is not None else None
        out.append({"hour": h, "today": today, "yesterday": yesterday})
    return out
