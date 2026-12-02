from datetime import date, datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.core.security import require_roles
from app.repositories import dashboard
from app.schemas import Summary, HistoricalComparison, HourlyTrend

router = APIRouter()

# Matrice du sujet : GET /v1/dashboard/summary → admin, catalog_manager, analyst, logistics ; pas service_account.
READ = Depends(require_roles("admin", "catalog_manager", "analyst", "logistics"))


@router.get("/dashboard/summary", response_model=Summary, dependencies=[READ])
def get_summary():
    return dashboard.summary()


@router.get("/dashboard/comparison", response_model=HistoricalComparison, dependencies=[READ])
def get_comparison(
    through_hour: Optional[int] = Query(
        default=None,
        ge=0,
        le=23,
        description="Compare through this hour (0-23). Defaults to current hour minus 1."
    )
):
    """
    Compare today's real-time KPIs against yesterday's historical values.
    
    Returns percentage changes for revenue and orders, comparing:
    - Today's real-time values from PostgreSQL analytics
    - Yesterday's historical values from MinIO Consumption (Data Lake)
    
    The comparison uses the same time window (midnight through specified hour)
    to ensure a fair comparison.
    """
    return dashboard.historical_comparison(through_hour)


@router.get("/dashboard/hourly-trend", response_model=list[HourlyTrend], dependencies=[READ])
def get_hourly_trend(
    business_date: Optional[date] = Query(
        default=None,
        description="Date to get hourly trend for. Defaults to yesterday."
    )
):
    """
    Get historical hourly KPI trend for a specific date.
    
    Uses data from the MinIO Consumption zone (Data Lake).
    For today's data, use the /summary endpoint which reads from real-time analytics.
    """
    return dashboard.hourly_trend(business_date)