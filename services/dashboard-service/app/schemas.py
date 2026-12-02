"""Réponse de GET /v1/dashboard/summary : même forme que contracts/dashboard.openapi.yaml."""
from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel


class Today(BaseModel):
    orders: int
    orders_paid: int
    revenue_cents: int
    average_basket_cents: int | None
    payments_failed: int


class Hour(BaseModel):
    hour: datetime
    orders: int
    revenue_cents: int


class StockAlert(BaseModel):
    product_id: int
    remaining_units: int
    units_per_minute: float
    minutes_left: float
    raised_at: datetime


class WarehouseFill(BaseModel):
    warehouse_id: int
    used_units: int
    capacity_units: int
    fill_rate: float
    near_full: bool
    near_full_since: datetime | None
    measured_at: datetime


class Summary(BaseModel):
    data_as_of: datetime | None
    today: Today
    hourly: list[Hour]
    stock_alerts: list[StockAlert]
    warehouses: list[WarehouseFill]


# Historical comparison models

class KpiValue(BaseModel):
    """A KPI value with its source."""
    value: int
    source: str  # "realtime" or "historical"


class ComparisonMetric(BaseModel):
    """Comparison between today and yesterday for a single metric."""
    today: int
    yesterday: int | None
    change_percent: float | None  # None if yesterday is 0 or unavailable
    

class HistoricalComparison(BaseModel):
    """
    Comparison of today's real-time KPIs vs yesterday's historical values.
    
    Both windows cover the same time range: midnight through the specified hour.
    """
    through_hour: int
    comparison_time: datetime
    
    # Revenue comparison
    revenue: ComparisonMetric
    
    # Orders comparison
    orders: ComparisonMetric
    
    # Data availability
    today_source: str = "realtime"  # PostgreSQL analytics
    yesterday_source: str | None = None  # "historical" if available from lake
    yesterday_available: bool = False
    
    # Freshness information
    realtime_as_of: datetime | None = None
    historical_as_of: datetime | None = None


class HourlyTrend(BaseModel):
    """Historical hourly KPI for trend analysis."""
    business_date: date
    hour: int
    paid_orders: int
    revenue_cents: int
    average_order_value_cents: int | None