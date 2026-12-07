BASE = ("orders", "orders_paid", "revenue_cents", "payments_failed")
KPIS = ("orders", "orders_paid", "revenue_cents", "average_basket_cents", "payments_failed")
UNITS = {"revenue_cents": "cents", "average_basket_cents": "cents"}   # les autres : "count"


def total(rows) -> dict:
    rows = list(rows)
    return {k: sum(int(r[k]) for r in rows) for k in BASE}


# Panier moyen = CA ÷ commandes payées, jamais une moyenne de moyennes.
def value(kpi: str, sums: dict) -> int | None:
    if kpi == "average_basket_cents":
        return round(sums["revenue_cents"] / sums["orders_paid"]) if sums["orders_paid"] else None
    return sums[kpi]


def change_pct(today: int | None, yesterday: int | None) -> float | None:
    if today is None or not yesterday:
        return None
    return round((today - yesterday) / yesterday * 100, 1)


# R5 : on compare les heures pleines [0, until_hour[ des deux jours, jamais l'heure en cours.
def compare(today_by_hour: dict, yesterday_by_hour: dict, until_hour: int) -> dict:
    t = total(r for h, r in today_by_hour.items() if h < until_hour)
    y = total(r for h, r in yesterday_by_hour.items() if h < until_hour)
    out = {}
    for kpi in KPIS:
        tv, yv = value(kpi, t), value(kpi, y)
        out[kpi] = {"today": tv, "yesterday": yv, "change_pct": change_pct(tv, yv)}
    return out


def hours(kpi: str, today_by_hour: dict, yesterday_by_hour: dict | None, current_hour: int) -> list[dict]:
    zero = dict.fromkeys(BASE, 0)
    out = []
    for h in range(24):
        today = value(kpi, today_by_hour.get(h, zero)) if h <= current_hour else None
        yesterday = value(kpi, yesterday_by_hour.get(h, zero)) if yesterday_by_hour is not None else None
        out.append({"hour": h, "today": today, "yesterday": yesterday})
    return out
