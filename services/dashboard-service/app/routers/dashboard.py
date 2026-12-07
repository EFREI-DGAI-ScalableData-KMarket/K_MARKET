from fastapi import APIRouter, Depends

from app.core.security import require_roles
from app.repositories import dashboard, lake, logistics
from app.schemas import DataCatalog, KpiDetail, KpiName, LogisticsSummary, Summary

router = APIRouter()

# Matrice du sujet : GET /v1/dashboard/summary → admin, catalog_manager, analyst, logistics ; pas service_account.
READ = Depends(require_roles("admin", "catalog_manager", "analyst", "logistics"))
# Onglet Logistique : comme GET /v1/warehouses dans la matrice du sujet (pas catalog_manager).
LOGISTICS = Depends(require_roles("admin", "analyst", "logistics"))
# Page « Données » (catalogue du lake, tâches planifiées) : exploitation et BI.
DATA = Depends(require_roles("admin", "analyst"))


@router.get("/dashboard/summary", response_model=Summary, dependencies=[READ])
def get_summary():
    return dashboard.summary()


@router.get("/dashboard/kpi/{kpi}", response_model=KpiDetail, dependencies=[READ])
def get_kpi(kpi: KpiName):
    """Clic sur un KPI : 24 heures d'aujourd'hui et d'hier. KPI inconnu : 400 (validation)."""
    return dashboard.kpi_detail(kpi.value)


@router.get("/dashboard/logistics", response_model=LogisticsSummary, dependencies=[LOGISTICS])
def get_logistics():
    """Remplissage des entrepôts, historique 24 h et expéditions par statut, lus dans le lake (consumption)."""
    return logistics.summary()


@router.get("/dashboard/data-catalog", response_model=DataCatalog, dependencies=[DATA])
def get_data_catalog():
    """Catalogue du lake (4 zones) : zone, source, responsables, données personnelles, lignes ou fichiers, version, mise à jour."""
    rows = lake.data_catalog()
    if rows is None:
        return {"status": "unavailable", "datasets": []}
    order = {"raw": 0, "staging": 1, "curated": 2, "consumption": 3}
    rows.sort(key=lambda r: (order.get(r["zone"], 9), r["dataset_name"]))
    return {"status": "ok", "datasets": rows}

