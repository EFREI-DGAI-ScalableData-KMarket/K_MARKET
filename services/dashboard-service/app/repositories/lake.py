"""Lecture du data lake (tables Delta de la zone consumption sur MinIO, écrites par les jobs Spark).

- sales_hourly : historique des KPI (Vue d'ensemble, comparaison avec la veille) ;
- consumption(...) : tables de l'onglet Logistique (app/repositories/logistics.py).


Lecture sans Spark (bibliothèque deltalake). Format attendu : docs/kpi-definitions.md.
Le lake est facultatif pour la Vue d'ensemble : table absente, jour pas encore calculé ou MinIO arrêté
(profil « lake » non lancé) → None, et l'écran s'affiche sans comparaison. Jamais d'erreur 500 pour ça.
"""
import logging
import time
from datetime import date

from deltalake import DeltaTable
from deltalake.exceptions import TableNotFoundError

from app.core.config import settings

log = logging.getLogger(__name__)

COLUMNS = ["hour", "orders", "orders_paid", "revenue_cents", "payments_failed", "computed_at"]
# Un jour passé ne change qu'au recalcul de la nuit : 60 s de cache suffisent, et un échec n'est pas retenté
# à chaque rafraîchissement de l'écran (toutes les 10 s).
CACHE_SECONDS = 60
_cache: dict[date, tuple[float, dict | None]] = {}


def _storage_options() -> dict:
    return {
        "AWS_ACCESS_KEY_ID": settings.lake_access_key,
        "AWS_SECRET_ACCESS_KEY": settings.lake_secret_key,
        "AWS_ENDPOINT_URL": settings.lake_endpoint,
        "AWS_REGION": "us-east-1",          # MinIO ignore la région, le client S3 en exige une
        "AWS_ALLOW_HTTP": "true",           # MinIO sur le réseau Docker, sans TLS
        "connect_timeout": "2s",
        "timeout": "3s",
        "max_retries": "0",                 # lake arrêté : réponse immédiate au lieu de ~2 s de nouveaux essais
    }


def sales_hourly(day: date) -> dict | None:
    """{heure locale: ligne} pour un jour, ou None si ce jour n'est pas lisible dans le lake."""
    now = time.monotonic()
    hit = _cache.get(day)
    if hit and now - hit[0] < CACHE_SECONDS:
        return hit[1]
    result = _read(day)
    _cache[day] = (now, result)
    return result


def _read(day: date) -> dict | None:
    if not settings.lake_access_key:
        return None
    uri = f"s3://{settings.lake_bucket}/{settings.lake_sales_hourly_path}"
    try:
        table = DeltaTable(uri, storage_options=_storage_options())
        rows = table.to_pyarrow_table(filters=[("day", "=", day)], columns=COLUMNS, engine="datafusion").to_pylist()
    except TableNotFoundError:
        log.info("Historique absent du lake (%s) : affichage sans comparaison", uri)
        return None
    except Exception as e:  # MinIO arrêté, réseau, identifiants
        log.warning("Lake injoignable (%s) : affichage sans comparaison : %s", uri, e)
        return None
    if not rows:
        return None
    return {int(r["hour"]): r for r in rows}



# Tables logistiques : recalculées par le pipeline toutes les 10 min ; 30 s de cache pour l'écran (rafraîchi toutes les 10 s).
CONSUMPTION_CACHE_SECONDS = 30
_consumption_cache: dict[tuple, tuple[float, list | None]] = {}


def consumption(table: str, columns: list[str], filters: list | None = None) -> list[dict] | None:
    """Lignes de consumption/<table>, ou None si la table n'est pas lisible (lake arrêté, table pas encore écrite)."""
    key = (table, tuple(columns), tuple(filters or ()))
    now = time.monotonic()
    hit = _consumption_cache.get(key)
    if hit and now - hit[0] < CONSUMPTION_CACHE_SECONDS:
        return hit[1]
    result = _read_consumption(table, columns, filters)
    _consumption_cache[key] = (now, result)
    return result


def _read_consumption(table: str, columns: list[str], filters: list | None) -> list[dict] | None:
    if not settings.lake_access_key:
        return None
    uri = f"s3://{settings.lake_bucket}/consumption/{table}"
    try:
        dt = DeltaTable(uri, storage_options=_storage_options())
        return dt.to_pyarrow_table(filters=filters or None, columns=columns, engine="datafusion").to_pylist()
    except TableNotFoundError:
        log.info("Table absente du lake (%s) : pas encore calculée", uri)
        return None
    except Exception as e:  # MinIO arrêté, réseau, identifiants
        log.warning("Lake injoignable (%s) : %s", uri, e)
        return None


# Catalogue de données (metadata/data_catalog, écrit par data_catalog.py à la fin de chaque passage du pipeline).
CATALOG_COLUMNS = ["dataset_name", "zone", "path", "source_service", "business_owner", "technical_owner",
                   "description", "pii_fields", "format", "file_count", "row_count", "delta_version",
                   "last_updated_at", "catalog_updated_at"]
CATALOG_CACHE_SECONDS = 30
_catalog_cache: tuple[float, list | None] | None = None


def data_catalog() -> list[dict] | None:
    """Une ligne par jeu de données du lake, ou None si le catalogue n'est pas lisible (lake arrêté, pas encore écrit)."""
    global _catalog_cache
    now = time.monotonic()
    if _catalog_cache and now - _catalog_cache[0] < CATALOG_CACHE_SECONDS:
        return _catalog_cache[1]
    result = _read_catalog()
    _catalog_cache = (now, result)
    return result


def _read_catalog() -> list[dict] | None:
    if not settings.lake_access_key:
        return None
    uri = f"s3://{settings.lake_bucket}/{settings.lake_catalog_path}"
    try:
        dt = DeltaTable(uri, storage_options=_storage_options())
        rows = dt.to_pyarrow_table(engine="datafusion").to_pylist()
        # Toutes les colonnes puis celles attendues : un catalogue écrit par une version plus ancienne du pipeline
        # (sans format ni file_count) reste lisible jusqu'au passage suivant.
        return [{c: r.get(c) for c in CATALOG_COLUMNS} | {"format": r.get("format") or "delta"} for r in rows]
    except TableNotFoundError:
        log.info("Catalogue absent du lake (%s) : le pipeline ne l'a pas encore écrit", uri)
        return None
    except Exception as e:  # MinIO arrêté, réseau, identifiants
        log.warning("Lake injoignable (%s) : %s", uri, e)
        return None

