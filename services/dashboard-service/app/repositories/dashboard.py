"""Lecture du schéma analytics, écrit par le job Spark temps réel (spark/streaming/realtime.py)."""
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from app.db import connect

log = logging.getLogger("dashboard-repository")

DAY_START = "(date_trunc('day', now() AT TIME ZONE 'Europe/Paris') AT TIME ZONE 'Europe/Paris')"

TODAY = f"""
SELECT COALESCE(SUM(orders_placed), 0)::bigint   AS orders,
       COALESCE(SUM(orders_paid), 0)::bigint     AS orders_paid,
       COALESCE(SUM(revenue_cents), 0)::bigint   AS revenue_cents,
       COALESCE(SUM(payments_failed), 0)::bigint AS payments_failed
FROM analytics.kpi_minute
WHERE window_start >= {DAY_START}
"""

HOURLY = f"""
SELECT date_trunc('hour', window_start)  AS hour,
       SUM(orders_placed)::bigint        AS orders,
       SUM(revenue_cents)::bigint        AS revenue_cents
FROM analytics.kpi_minute
WHERE window_start >= {DAY_START}
GROUP BY 1 ORDER BY 1
"""

TODAY_THROUGH_HOUR = """
SELECT COALESCE(SUM(orders_paid), 0)::bigint     AS orders_paid,
       COALESCE(SUM(revenue_cents), 0)::bigint   AS revenue_cents
FROM analytics.kpi_minute
WHERE window_start >= (date_trunc('day', now() AT TIME ZONE 'Europe/Paris') AT TIME ZONE 'Europe/Paris')
  AND window_start < (date_trunc('day', now() AT TIME ZONE 'Europe/Paris') AT TIME ZONE 'Europe/Paris') 
                      + make_interval(hours => %s + 1)
"""

ALERTS = """
SELECT product_id, remaining_units, units_per_minute, minutes_left, raised_at
FROM analytics.stock_alerts WHERE active ORDER BY minutes_left
"""

WAREHOUSES = """
SELECT warehouse_id, used_units, capacity_units, fill_rate, near_full, near_full_since, measured_at
FROM analytics.warehouse_fill ORDER BY warehouse_id
"""

DATA_AS_OF = """
SELECT GREATEST((SELECT max(updated_at) FROM analytics.kpi_minute),
                (SELECT max(updated_at) FROM analytics.demand_minute),
                (SELECT max(updated_at) FROM analytics.warehouse_fill)) AS data_as_of
"""


def summary() -> dict:
    with connect() as conn:
        today = conn.execute(TODAY).fetchone()
        hourly = conn.execute(HOURLY).fetchall()
        alerts = conn.execute(ALERTS).fetchall()
        warehouses = conn.execute(WAREHOUSES).fetchall()
        data_as_of = conn.execute(DATA_AS_OF).fetchone()["data_as_of"]

    paid = today["orders_paid"]
    today["average_basket_cents"] = round(today["revenue_cents"] / paid) if paid else None
    return {"data_as_of": data_as_of, "today": today, "hourly": hourly,
            "stock_alerts": alerts, "warehouses": warehouses}


def get_today_through_hour(through_hour: int) -> dict:
    """Get today's real-time KPIs through a specific hour."""
    with connect() as conn:
        row = conn.execute(TODAY_THROUGH_HOUR, (through_hour,)).fetchone()
        data_as_of = conn.execute(DATA_AS_OF).fetchone()["data_as_of"]
    return {"orders_paid": row["orders_paid"], "revenue_cents": row["revenue_cents"], "data_as_of": data_as_of}


def historical_comparison(through_hour: Optional[int] = None) -> dict:
    """Compare today's real-time KPIs against yesterday's historical values."""
    now_paris = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=1)))
    if through_hour is None:
        through_hour = max(0, now_paris.hour - 1)
    
    today_data = get_today_through_hour(through_hour)
    today_orders = today_data["orders_paid"]
    today_revenue = today_data["revenue_cents"]
    realtime_as_of = today_data["data_as_of"]
    
    yesterday_orders, yesterday_revenue = None, None
    yesterday_available, yesterday_source, historical_as_of = False, None, None
    
    try:
        from app.repositories.lake import read_sales_hourly_cumulative, get_lake_last_updated
        yesterday = date.today() - timedelta(days=1)
        yesterday_data = read_sales_hourly_cumulative(yesterday, through_hour)
        if yesterday_data:
            yesterday_orders = yesterday_data["paid_orders"]
            yesterday_revenue = yesterday_data["revenue_cents"]
            yesterday_available, yesterday_source = True, "historical"
            historical_as_of = get_lake_last_updated()
    except Exception as e:
        log.warning("Could not read historical data: %s", e)
    
    def calc_change(today_val, yesterday_val):
        if yesterday_val is None or yesterday_val == 0:
            return None
        return round(((today_val - yesterday_val) / yesterday_val) * 100, 2)
    
    return {
        "through_hour": through_hour, "comparison_time": datetime.now(timezone.utc),
        "revenue": {"today": today_revenue, "yesterday": yesterday_revenue, "change_percent": calc_change(today_revenue, yesterday_revenue)},
        "orders": {"today": today_orders, "yesterday": yesterday_orders, "change_percent": calc_change(today_orders, yesterday_orders)},
        "today_source": "realtime", "yesterday_source": yesterday_source, "yesterday_available": yesterday_available,
        "realtime_as_of": realtime_as_of, "historical_as_of": historical_as_of
    }


def hourly_trend(business_date: Optional[date] = None) -> list[dict]:
    """Get historical hourly KPI trend for a specific date from the lake."""
    if business_date is None:
        business_date = date.today() - timedelta(days=1)
    try:
        from app.repositories.lake import read_sales_hourly
        hourly = read_sales_hourly(business_date)
        return [{"business_date": business_date, "hour": h["hour"], "paid_orders": h["paid_orders"],
                 "revenue_cents": h["revenue_cents"], "average_order_value_cents": h.get("average_order_value_cents")} for h in hourly]
    except Exception as e:
        log.warning("Could not read hourly trend: %s", e)
        return []
