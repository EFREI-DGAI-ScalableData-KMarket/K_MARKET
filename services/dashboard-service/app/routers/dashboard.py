from fastapi import APIRouter, Depends

from app.core.security import require_roles
from app.repositories import dashboard
from app.schemas import KpiDetail, KpiName, Summary

router = APIRouter()

# Matrice du sujet : GET /v1/dashboard/summary → admin, catalog_manager, analyst, logistics ; pas service_account.
READ = Depends(require_roles("admin", "catalog_manager", "analyst", "logistics"))


@router.get("/dashboard/summary", response_model=Summary, dependencies=[READ])
def get_summary():
    return dashboard.summary()


@router.get("/dashboard/kpi/{kpi}", response_model=KpiDetail, dependencies=[READ])
def get_kpi(kpi: KpiName):
    """Clic sur un KPI : 24 heures d'aujourd'hui et d'hier. KPI inconnu : 400 (validation)."""
    return dashboard.kpi_detail(kpi.value)