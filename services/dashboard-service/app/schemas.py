"""Réponses de dashboard-service : même forme que contracts/dashboard.openapi.yaml."""
from datetime import datetime
from enum import Enum
from typing import Literal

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


class ActivityAlert(BaseModel):
    """payment_failures : observed = refus sur 5 min, reference = % de refus.
    order_spike : observed = commandes sur 5 min, reference = moyenne par 5 min de l'heure d'avant."""
    kind: Literal["payment_failures", "order_spike"]
    observed: int
    reference: float
    raised_at: datetime


class WarehouseFill(BaseModel):
    warehouse_id: int
    used_units: int
    capacity_units: int
    fill_rate: float
    near_full: bool
    near_full_since: datetime | None
    measured_at: datetime


class KpiName(str, Enum):
    orders = "orders"
    orders_paid = "orders_paid"
    revenue_cents = "revenue_cents"
    average_basket_cents = "average_basket_cents"
    payments_failed = "payments_failed"


class KpiComparison(BaseModel):
    today: int | None
    yesterday: int | None
    change_pct: float | None


class Comparisons(BaseModel):
    orders: KpiComparison
    orders_paid: KpiComparison
    revenue_cents: KpiComparison
    average_basket_cents: KpiComparison
    payments_failed: KpiComparison


class Comparison(BaseModel):
    status: Literal["ok", "too_early", "no_history"]
    until: datetime | None
    history_as_of: datetime | None
    kpis: Comparisons | None


class Summary(BaseModel):
    data_as_of: datetime | None
    stream_alive_at: datetime | None
    today: Today
    hourly: list[Hour]
    stock_alerts: list[StockAlert]
    activity_alerts: list[ActivityAlert]
    warehouses: list[WarehouseFill]
    comparison: Comparison


class KpiHour(BaseModel):
    hour: int
    today: int | None
    yesterday: int | None


class KpiDetail(BaseModel):
    kpi: KpiName
    unit: Literal["count", "cents"]
    history_status: Literal["ok", "no_history"]
    history_as_of: datetime | None
    hours: list[KpiHour]


# --- GET /v1/dashboard/logistics (onglet Logistique : état courant du flux, historique du lake) ---

class LogisticsWarehouse(BaseModel):
    warehouse_id: int
    name: str
    used_units: int
    capacity_units: int
    fill_rate: float
    status: Literal["normal", "near_full"]
    measured_at: datetime | None


class LogisticsHour(BaseModel):
    warehouse_id: int
    hour: datetime
    fill_rate: float


class LogisticsSummary(BaseModel):
    status: Literal["ok", "no_data"]
    fill_source: Literal["stream", "lake"] | None
    live_as_of: datetime | None
    data_as_of: datetime | None
    near_full_threshold: float
    warehouses: list[LogisticsWarehouse]
    history: list[LogisticsHour]


class DatasetEntry(BaseModel):
    """Un jeu de données du lake, tel que décrit par le catalogue (data-pipeline/batch/data_catalog.py)."""
    dataset_name: str
    zone: str
    path: str
    source_service: str | None
    business_owner: str | None
    technical_owner: str | None
    description: str | None
    pii_fields: str | None
    format: Literal["delta", "json"]  # json : dossier raw (fichiers tels qu'ils arrivent, sans version)
    file_count: int | None          # dossiers raw : nombre de fichiers de données
    row_count: int | None           # None : table pas encore écrite (ou dossier raw)
    delta_version: int | None
    last_updated_at: datetime | None
    catalog_updated_at: datetime | None


class DataCatalog(BaseModel):
    """status = unavailable : lake arrêté ou catalogue pas encore écrit (premier passage du pipeline)."""
    status: Literal["ok", "unavailable"]
    datasets: list[DatasetEntry]

