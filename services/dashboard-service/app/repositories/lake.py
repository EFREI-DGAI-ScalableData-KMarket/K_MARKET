"""
Lake Repository - Reads historical KPIs from MinIO Consumption zone.

Uses deltalake Python library to read Delta tables directly without Spark.
Provides caching to avoid frequent S3 reads for dashboard requests.
"""

import logging
import os
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from typing import Optional

import pyarrow.parquet as pq
from deltalake import DeltaTable

from app.core.config import settings

log = logging.getLogger("lake-repository")

# S3A storage options for MinIO
def _storage_options():
    return {
        "AWS_ENDPOINT_URL": settings.minio_endpoint,
        "AWS_ACCESS_KEY_ID": settings.minio_access_key,
        "AWS_SECRET_ACCESS_KEY": settings.minio_secret_key,
        "AWS_REGION": "us-east-1",  # Dummy region for MinIO
        "AWS_ALLOW_HTTP": "true" if not settings.minio_endpoint.startswith("https") else "false",
        "AWS_S3_ALLOW_UNSAFE_RENAME": "true",
    }


def _consumption_path(table: str) -> str:
    """Build S3 path for consumption table."""
    return f"s3://{settings.minio_bucket}/consumption/{table}"


class LakeCache:
    """Simple time-based cache for lake data."""
    
    def __init__(self, ttl_seconds: int = 60):
        self.ttl_seconds = ttl_seconds
        self._cache = {}
        self._timestamps = {}
    
    def get(self, key: str):
        if key in self._cache:
            ts = self._timestamps.get(key, datetime.min)
            if datetime.now() - ts < timedelta(seconds=self.ttl_seconds):
                return self._cache[key]
        return None
    
    def set(self, key: str, value):
        self._cache[key] = value
        self._timestamps[key] = datetime.now()


# Global cache instance
_lake_cache = LakeCache(ttl_seconds=30)


def read_sales_daily(business_date: date) -> Optional[dict]:
    """
    Read daily sales KPIs for a specific date.
    
    Returns:
        dict with keys: paid_orders, revenue_cents, average_order_value_cents, unique_customers
        or None if data not available
    """
    cache_key = f"sales_daily:{business_date}"
    cached = _lake_cache.get(cache_key)
    if cached is not None:
        return cached
    
    try:
        dt = DeltaTable(_consumption_path("sales_daily"), storage_options=_storage_options())
        df = dt.to_pandas()
        
        # Filter for specific date
        df["business_date"] = df["business_date"].dt.date
        row = df[df["business_date"] == business_date]
        
        if row.empty:
            return None
        
        result = {
            "business_date": str(business_date),
            "paid_orders": int(row["paid_orders"].iloc[0]),
            "revenue_cents": int(row["revenue_cents"].iloc[0]),
            "average_order_value_cents": int(row["average_order_value_cents"].iloc[0]) if row["average_order_value_cents"].iloc[0] else 0,
            "unique_customers": int(row["unique_customers"].iloc[0]) if "unique_customers" in row.columns else 0,
        }
        
        _lake_cache.set(cache_key, result)
        return result
        
    except Exception as e:
        log.warning("Failed to read sales_daily for %s: %s", business_date, e)
        return None


def read_sales_hourly(business_date: date, hour: Optional[int] = None) -> list[dict]:
    """
    Read hourly sales KPIs for a specific date.
    
    Args:
        business_date: The business date
        hour: Optional specific hour (0-23). If None, returns all hours.
    
    Returns:
        List of dicts with hourly KPIs
    """
    cache_key = f"sales_hourly:{business_date}:{hour}"
    cached = _lake_cache.get(cache_key)
    if cached is not None:
        return cached
    
    try:
        dt = DeltaTable(_consumption_path("sales_hourly"), storage_options=_storage_options())
        df = dt.to_pandas()
        
        df["business_date"] = df["business_date"].dt.date
        filtered = df[df["business_date"] == business_date]
        
        if hour is not None:
            filtered = filtered[filtered["hour"] == hour]
        
        result = []
        for _, row in filtered.iterrows():
            result.append({
                "business_date": str(row["business_date"]),
                "hour": int(row["hour"]),
                "paid_orders": int(row["paid_orders"]),
                "revenue_cents": int(row["revenue_cents"]),
                "average_order_value_cents": int(row["average_order_value_cents"]) if row["average_order_value_cents"] else 0,
            })
        
        result.sort(key=lambda x: x["hour"])
        _lake_cache.set(cache_key, result)
        return result
        
    except Exception as e:
        log.warning("Failed to read sales_hourly for %s: %s", business_date, e)
        return []


def read_sales_hourly_cumulative(business_date: date, through_hour: int) -> Optional[dict]:
    """
    Read cumulative sales KPIs from midnight through a specific hour.
    
    Used for comparing "today at 11:00" vs "yesterday at 11:00".
    
    Args:
        business_date: The business date
        through_hour: Hour to sum through (inclusive, 0-23)
    
    Returns:
        dict with cumulative KPIs through that hour
    """
    hourly = read_sales_hourly(business_date)
    
    if not hourly:
        return None
    
    # Sum all hours up to and including through_hour
    filtered = [h for h in hourly if h["hour"] <= through_hour]
    
    if not filtered:
        return None
    
    return {
        "business_date": str(business_date),
        "through_hour": through_hour,
        "paid_orders": sum(h["paid_orders"] for h in filtered),
        "revenue_cents": sum(h["revenue_cents"] for h in filtered),
    }


def get_yesterday_comparison(current_hour: int) -> Optional[dict]:
    """
    Get yesterday's KPIs through the same hour for comparison.
    
    Args:
        current_hour: Current hour (0-23) to compare through
    
    Returns:
        dict with yesterday's cumulative KPIs through that hour
    """
    yesterday = date.today() - timedelta(days=1)
    return read_sales_hourly_cumulative(yesterday, current_hour)


def check_lake_available() -> bool:
    """Check if the lake consumption data is accessible."""
    try:
        dt = DeltaTable(_consumption_path("sales_daily"), storage_options=_storage_options())
        df = dt.to_pandas()
        return not df.empty
    except Exception as e:
        log.debug("Lake not available: %s", e)
        return False


def get_lake_last_updated() -> Optional[datetime]:
    """Get the last update time from consumption tables."""
    try:
        dt = DeltaTable(_consumption_path("sales_daily"), storage_options=_storage_options())
        df = dt.to_pandas()
        
        if "updated_at" in df.columns and not df.empty:
            return df["updated_at"].max()
        return None
    except Exception:
        return None
