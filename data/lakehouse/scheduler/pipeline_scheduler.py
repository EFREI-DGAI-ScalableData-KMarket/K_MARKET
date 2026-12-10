#!/usr/bin/env python3

import logging
import os
import subprocess
import sys
from datetime import datetime, timezone

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from prometheus_client import Gauge, start_http_server

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s"
)
log = logging.getLogger("pipeline-scheduler")

PIPELINE_ENABLED = os.getenv("PIPELINE_ENABLED", "false").lower() == "true"
PIPELINE_SCHEDULE = os.getenv("PIPELINE_SCHEDULE", "*/10 * * * *")
SPARK_MASTER = os.getenv("SPARK_MASTER", "spark://spark-master:7077")
SPARK_SUBMIT = os.getenv("SPARK_SUBMIT", "/opt/spark/bin/spark-submit")
JOBS_PATH = os.getenv("JOBS_PATH", "/opt/spark/jobs/batch")
METRICS_PORT = int(os.getenv("METRICS_PORT", "9102"))

TASK_LAST_SUCCESS = Gauge("kmarket_task_last_success_timestamp_seconds",
                          "Heure (epoch, s) de la dernière réussite d'une tâche planifiée", ["task"])

SPARK_CONF = [
    "--master", SPARK_MASTER,
    "--conf", "spark.jars.ivy=/tmp/.ivy2",
    # Jars de Delta et de s3a présents dans l'image du worker : classpath plutôt que --jars, qui recopiait
    # ~300 Mo par job dans le dossier de travail du worker (disque plein).
    "--conf", "spark.driver.extraClassPath=/opt/spark/jars/delta/*",
    "--conf", "spark.executor.extraClassPath=/opt/spark/jars/delta/*",
    "--conf", "spark.sql.extensions=io.delta.sql.DeltaSparkSessionExtension",
    "--conf", "spark.sql.catalog.spark_catalog=org.apache.spark.sql.delta.catalog.DeltaCatalog",
    # 1 cœur et 512 Mo : le batch tourne à côté du temps réel et de l'ingestion raw (worker : 4 cœurs, 2 Go)
    "--conf", "spark.cores.max=1",
    "--conf", "spark.executor.memory=512m",
]

PIPELINE_STAGES = [
    ("raw_to_staging", "raw_to_staging.py"),
    ("staging_to_curated", "staging_to_curated.py"),
    ("curated_to_consumption", "curated_to_consumption.py"),
    ("logistics", "logistics_pipeline.py"),       # raw/kafka + entrepôts -> remplissage et expéditions
    ("data_catalog", "data_catalog.py"),          # date de mise à jour de chaque jeu dans le catalogue
]


def run_spark_job(job_name: str, script: str) -> bool:
    script_path = f"{JOBS_PATH}/{script}"
    
    cmd = [SPARK_SUBMIT] + SPARK_CONF + [script_path]
    
    log.info("Début de l'étape : %s", job_name)
    log.info("Commande : %s", " ".join(cmd))
    
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=3600
        )
        
        if result.returncode == 0:
            log.info("Étape %s terminée", job_name)
            return True
        else:
            log.error(
                "Étape %s en échec (code de sortie %d)",
                job_name, result.returncode
            )
            log.error("STDOUT: %s", result.stdout[-2000:] if result.stdout else "")
            log.error("STDERR: %s", result.stderr[-2000:] if result.stderr else "")
            return False
            
    except subprocess.TimeoutExpired:
        log.error("Étape %s interrompue après 1 heure", job_name)
        return False
    except Exception as e:
        log.exception("Étape %s en échec : %s", job_name, e)
        return False


def run_pipeline():
    started_at = datetime.now(timezone.utc)
    run_id = started_at.strftime("%Y%m%dT%H%M%SZ")
    
    log.info("="*60)
    log.info("Début du pipeline du data lake : run_id=%s", run_id)
    log.info("="*60)
    
    success_count = 0
    
    for stage_name, script in PIPELINE_STAGES:
        if not run_spark_job(stage_name, script):
            log.error(
                "Échec du pipeline à l'étape %s (run_id=%s)",
                stage_name, run_id
            )
            return False
        success_count += 1
    
    elapsed = (datetime.now(timezone.utc) - started_at).total_seconds()
    TASK_LAST_SUCCESS.labels("lake_pipeline").set_to_current_time()
    
    log.info("="*60)
    log.info(
        "Pipeline terminé : run_id=%s, étapes=%d, durée=%.1fs",
        run_id, success_count, elapsed
    )
    log.info("="*60)
    
    return True


def run_pipeline_job():
    try:
        run_pipeline()
    except Exception as e:
        log.exception("Échec du pipeline : %s", e)


def main():
    if not PIPELINE_ENABLED:
        log.warning("Planificateur du pipeline désactivé (PIPELINE_ENABLED != 'true')")
        log.info("Pour l'activer : PIPELINE_ENABLED=true")
        log.info("Arrêt.")
        sys.exit(0)
    
    start_http_server(METRICS_PORT)
    log.info("Pipeline scheduler starting (métriques sur :%d/metrics)", METRICS_PORT)
    log.info("Planning : %s", PIPELINE_SCHEDULE)
    log.info("Spark master : %s", SPARK_MASTER)
    
    try:
        parts = PIPELINE_SCHEDULE.split()
        if len(parts) == 5:
            minute, hour, day, month, day_of_week = parts
            trigger = CronTrigger(
                minute=minute,
                hour=hour,
                day=day,
                month=month,
                day_of_week=day_of_week,
                timezone="UTC"
            )
        else:
            log.error("Expression cron invalide : %s", PIPELINE_SCHEDULE)
            sys.exit(1)
    except Exception as e:
        log.error("Planning illisible : %s", e)
        sys.exit(1)
    
    scheduler = BlockingScheduler(timezone="UTC")
    
    scheduler.add_job(
        run_pipeline_job,
        trigger=trigger,
        id="data_lake_pipeline",
        name="Data Lake Pipeline",
        max_instances=1,
        coalesce=True,
    )
    
    # Avant start(), le job n'a pas encore de next_run_time (APScheduler 3) : on le demande au déclencheur.
    log.info("Planificateur démarré. Prochain passage : %s", trigger.get_next_fire_time(None, datetime.now(timezone.utc)))
    
    if os.getenv("PIPELINE_RUN_ON_START", "false").lower() == "true":
        log.info("Lancement du pipeline au démarrage (PIPELINE_RUN_ON_START=true)")
        run_pipeline_job()
    
    try:
        scheduler.start()
    except KeyboardInterrupt:
        log.info("Planificateur arrêté")


if __name__ == "__main__":
    main()
