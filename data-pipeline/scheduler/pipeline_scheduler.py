#!/usr/bin/env python3
"""
Data Lake Pipeline Scheduler

Orchestrates the complete data lake pipeline on a schedule:
1. Raw → Staging
2. Staging → Curated  
3. Curated → Consumption

Runs as a standalone service that submits Spark jobs via spark-submit.

Schedule configuration via environment variables:
- PIPELINE_SCHEDULE: Cron expression (default: "0 3 * * *" = 3:00 AM daily)
- PIPELINE_ENABLED: "true" to enable (default: "false")
"""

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

# Configuration
PIPELINE_ENABLED = os.getenv("PIPELINE_ENABLED", "false").lower() == "true"
PIPELINE_SCHEDULE = os.getenv("PIPELINE_SCHEDULE", "*/10 * * * *")  # Every 10 mins
SPARK_MASTER = os.getenv("SPARK_MASTER", "spark://spark-master:7077")
SPARK_SUBMIT = os.getenv("SPARK_SUBMIT", "/opt/spark/bin/spark-submit")
JOBS_PATH = os.getenv("JOBS_PATH", "/opt/spark/jobs/batch")
METRICS_PORT = int(os.getenv("METRICS_PORT", "9102"))

# Même métrique que les services (page « Données », alerte TaskLate) : dernier passage complet du pipeline.
TASK_LAST_SUCCESS = Gauge("kmarket_task_last_success_timestamp_seconds",
                          "Heure (epoch, s) de la dernière réussite d'une tâche planifiée", ["task"])

# Spark configuration for Delta Lake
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

# Pipeline stages in execution order
PIPELINE_STAGES = [
    ("raw_to_staging", "raw_to_staging.py"),
    ("staging_to_curated", "staging_to_curated.py"),
    ("curated_to_consumption", "curated_to_consumption.py"),
    ("logistics", "logistics_pipeline.py"),       # raw/kafka + entrepôts -> remplissage et expéditions
    ("data_catalog", "data_catalog.py"),          # date de mise à jour de chaque jeu dans le catalogue
]


def run_spark_job(job_name: str, script: str) -> bool:
    """
    Submit a Spark job and wait for completion.
    
    Returns True if successful, False otherwise.
    """
    script_path = f"{JOBS_PATH}/{script}"
    
    cmd = [SPARK_SUBMIT] + SPARK_CONF + [script_path]
    
    log.info("Starting stage: %s", job_name)
    log.info("Command: %s", " ".join(cmd))
    
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=3600  # 1 hour timeout per stage
        )
        
        if result.returncode == 0:
            log.info("Stage %s completed successfully", job_name)
            return True
        else:
            log.error(
                "Stage %s failed with exit code %d",
                job_name, result.returncode
            )
            log.error("STDOUT: %s", result.stdout[-2000:] if result.stdout else "")
            log.error("STDERR: %s", result.stderr[-2000:] if result.stderr else "")
            return False
            
    except subprocess.TimeoutExpired:
        log.error("Stage %s timed out after 1 hour", job_name)
        return False
    except Exception as e:
        log.exception("Stage %s failed with exception: %s", job_name, e)
        return False


def run_pipeline():
    """
    Execute the complete data lake pipeline.
    
    Runs all stages in order. Stops on first failure.
    """
    started_at = datetime.now(timezone.utc)
    run_id = started_at.strftime("%Y%m%dT%H%M%SZ")
    
    log.info("="*60)
    log.info("Starting Data Lake Pipeline: run_id=%s", run_id)
    log.info("="*60)
    
    success_count = 0
    
    for stage_name, script in PIPELINE_STAGES:
        if not run_spark_job(stage_name, script):
            log.error(
                "Pipeline FAILED at stage: %s (run_id=%s)",
                stage_name, run_id
            )
            return False
        success_count += 1
    
    elapsed = (datetime.now(timezone.utc) - started_at).total_seconds()
    TASK_LAST_SUCCESS.labels("lake_pipeline").set_to_current_time()
    
    log.info("="*60)
    log.info(
        "Pipeline completed successfully: run_id=%s, stages=%d, elapsed=%.1fs",
        run_id, success_count, elapsed
    )
    log.info("="*60)
    
    return True


def run_pipeline_job():
    """Job wrapper for the scheduler."""
    try:
        run_pipeline()
    except Exception as e:
        log.exception("Pipeline job failed: %s", e)


def main():
    if not PIPELINE_ENABLED:
        log.warning("Pipeline scheduler is DISABLED (PIPELINE_ENABLED != 'true')")
        log.info("To enable, set PIPELINE_ENABLED=true")
        log.info("Exiting.")
        sys.exit(0)
    
    start_http_server(METRICS_PORT)
    log.info("Pipeline scheduler starting (métriques sur :%d/metrics)", METRICS_PORT)
    log.info("Schedule: %s", PIPELINE_SCHEDULE)
    log.info("Spark master: %s", SPARK_MASTER)
    
    # Parse cron expression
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
            log.error("Invalid cron expression: %s", PIPELINE_SCHEDULE)
            sys.exit(1)
    except Exception as e:
        log.error("Failed to parse schedule: %s", e)
        sys.exit(1)
    
    # Create scheduler
    scheduler = BlockingScheduler(timezone="UTC")
    
    # Add pipeline job
    scheduler.add_job(
        run_pipeline_job,
        trigger=trigger,
        id="data_lake_pipeline",
        name="Data Lake Pipeline",
        max_instances=1,  # Prevent overlapping runs
        coalesce=True,    # Skip missed runs
    )
    
    # Avant start(), le job n'a pas encore de next_run_time (APScheduler 3) : on le demande au déclencheur.
    log.info("Scheduler started. Next run: %s", trigger.get_next_fire_time(None, datetime.now(timezone.utc)))
    
    # Also run once at startup if requested
    if os.getenv("PIPELINE_RUN_ON_START", "false").lower() == "true":
        log.info("Running pipeline on startup (PIPELINE_RUN_ON_START=true)")
        run_pipeline_job()
    
    try:
        scheduler.start()
    except KeyboardInterrupt:
        log.info("Scheduler stopped")


if __name__ == "__main__":
    main()
