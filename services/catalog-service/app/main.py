import logging
import os
from contextlib import asynccontextmanager

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from prometheus_client import Gauge
from prometheus_fastapi_instrumentator import Instrumentator

from app.routers import catalog
from app.schemas.catalog import service
from app.services.images import product_svg

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("catalog-service")

# Scheduler for batch export
scheduler = BackgroundScheduler(timezone="UTC")

# Même métrique que les autres services (page « Données », alerte TaskLate) : heure de la dernière réussite.
TASK_LAST_SUCCESS = Gauge("kmarket_task_last_success_timestamp_seconds",
                          "Heure (epoch, s) de la dernière réussite d'une tâche planifiée", ["task"])


def run_catalog_export():
    """Background job to export catalog to MinIO."""
    if os.getenv("BATCH_EXPORT_ENABLED", "false").lower() != "true":
        return
    
    try:
        from app.batch.catalog_raw_export import export_products
        count = export_products()
        TASK_LAST_SUCCESS.labels("catalog_export").set_to_current_time()
        log.info("Scheduled catalog export completed: %d products", count)
    except Exception as e:
        log.exception("Scheduled catalog export failed: %s", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup/shutdown lifecycle."""
    # Start scheduler if export is enabled
    if os.getenv("BATCH_EXPORT_ENABLED", "false").lower() == "true":
        cron_expr = os.getenv("BATCH_EXPORT_CRON", "0 2 * * *")  # chaque nuit à 2 h UTC
        try:
            parts = cron_expr.split()
            if len(parts) == 5:
                minute, hour, day, month, day_of_week = parts
                trigger = CronTrigger(
                    minute=minute, hour=hour, day=day,
                    month=month, day_of_week=day_of_week, timezone="UTC"
                )
                scheduler.add_job(
                    run_catalog_export, trigger=trigger,
                    id="catalog_export", name="Catalog Raw Export",
                    max_instances=1, coalesce=True
                )
                # Rattrapage au démarrage : une machine en veille à 2 h (Codespace) manquerait l'export de la nuit.
                scheduler.add_job(run_catalog_export, id="catalog_export_startup", name="Catalog Raw Export (démarrage)")
                scheduler.start()
                log.info("Catalog export scheduler started: %s", cron_expr)
        except Exception as e:
            log.error("Failed to start export scheduler: %s", e)
    
    yield
    
    # Shutdown
    if scheduler.running:
        scheduler.shutdown(wait=False)
        log.info("Catalog export scheduler stopped")


app = FastAPI(title="Catalog Service", version="1.0.0", lifespan=lifespan)


@app.get("/v1/health")
def health():
    return {"status": "ok", "version": "v1"}


@app.get("/v1/catalog/images/{product_id}.svg", include_in_schema=False)
def product_image(product_id: int):
    """Visuel du produit, public (une balise <img> n'envoie pas de jeton)."""
    doc = service().get_product(product_id)
    if doc is None:
        raise HTTPException(404, "Produit introuvable")
    return Response(product_svg(doc), media_type="image/svg+xml",
                    headers={"Cache-Control": "public, max-age=300"})


app.include_router(catalog.router, prefix="/v1/catalog")

# Métriques Prometheus sur /metrics (lues par Prometheus sur le réseau Docker, non routées par la gateway)
Instrumentator().instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)