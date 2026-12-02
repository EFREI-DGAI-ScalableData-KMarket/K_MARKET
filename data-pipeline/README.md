# K-Market Data Lake Pipeline

Historical analytics pipeline built with Apache Spark, Delta Lake, and MinIO.

## Architecture

```
Operational Databases (PostgreSQL, MongoDB)
        │
        ▼
    Batch Ingestion (Scheduled)
    ├─ Orders Service: 2:00 AM UTC (orders, order_items, customers)
    └─ Catalog Service: 2:00 AM UTC (products)
        │
        ▼
    MinIO RAW Zone
    (JSONL snapshots, immutable)
        │
        ▼
    Spark Pipeline (Scheduled 3:00 AM UTC)
    ├─ RAW → STAGING (validation, deduplication, pseudonymization)
    ├─ STAGING → CURATED (business transformations)
    └─ CURATED → CONSUMPTION (KPI calculations)
        │
        ▼
    MinIO CONSUMPTION Zone
    (Delta Lake tables)
        │
        ▼
    Dashboard Service
    ├─ Today: PostgreSQL analytics (real-time)
    └─ Yesterday: MinIO Consumption (historical)
```

## Scheduled Jobs

The pipeline runs automatically when configured:

| Component | Schedule | Environment Variable | Default |
|-----------|----------|---------------------|---------|
| Orders Raw Export | 2:00 AM UTC | `BATCH_EXPORT_CRON` | `0 0 2 * * *` |
| Catalog Raw Export | 2:00 AM UTC | `CATALOG_BATCH_EXPORT_CRON` | `0 2 * * *` |
| Spark Pipeline | 3:00 AM UTC | `LAKE_PIPELINE_SCHEDULE` | `0 3 * * *` |

### Enable Scheduled Processing

Add these to your `.env` file:

```bash
# Enable Orders export (in orders-service)
# Already enabled by default in docker-compose

# Enable Catalog export
CATALOG_BATCH_EXPORT_ENABLED=true

# Enable Spark pipeline scheduler
LAKE_PIPELINE_ENABLED=true

# Optional: Run pipeline immediately on startup
LAKE_PIPELINE_RUN_ON_START=true
```

### Timeline

```
02:00 UTC  Orders Service exports orders, order_items, customers to Raw
02:00 UTC  Catalog Service exports products to Raw
03:00 UTC  Lake Scheduler runs:
           ├─ Raw → Staging (10-15 min)
           ├─ Staging → Curated (5-10 min)
           └─ Curated → Consumption (5-10 min)
~03:30 UTC Historical KPIs available in dashboard
```
    MinIO STAGING Zone
    (Delta Lake tables)
        │
        ▼
    Spark: STAGING → CURATED
    • Business transformations
    • Relationship validation
    • One record per business key
        │
        ▼
    MinIO CURATED Zone
    (Delta Lake tables)
        │
        ▼
    Spark: CURATED → CONSUMPTION
    • Historical KPI calculations
    • Daily/hourly aggregations
    • Product analytics
        │
        ▼
    MinIO CONSUMPTION Zone
    (Delta Lake tables)
        │
        ▼
    Dashboard Service
    • Real-time KPIs from PostgreSQL
    • Historical KPIs from MinIO
    • Today vs Yesterday comparison
```

## Data Zones

### Raw Zone
Immutable source data snapshots in JSONL format.

```
raw/
├── orders/
│   ├── orders/snapshot_date=YYYY-MM-DD/run_<id>.jsonl
│   ├── order_items/snapshot_date=YYYY-MM-DD/run_<id>.jsonl
│   ├── customers/snapshot_date=YYYY-MM-DD/run_<id>.jsonl
│   └── _manifests/
└── catalog/
    ├── products/snapshot_date=YYYY-MM-DD/run_<id>.jsonl
    └── _manifests/
```

### Staging Zone
Validated and deduplicated Delta Lake tables.

```
staging/
├── orders/
│   ├── orders/          (Delta table)
│   ├── order_items/     (Delta table)
│   └── customers/       (Delta table, email pseudonymized)
├── catalog/
│   └── products/        (Delta table)
├── quarantine/          (rejected records)
└── _quality_reports/    (validation metrics)
```

### Curated Zone
Business-oriented Delta Lake tables.

```
curated/
├── orders/              (one record per order_id)
├── order_items/         (historical prices preserved)
├── customers/           (dimension table)
├── products/            (dimension table)
└── _reports/            (curation reports)
```

### Consumption Zone
Analytical Delta Lake tables for dashboards.

```
consumption/
├── sales_daily/         (daily KPIs)
├── sales_hourly/        (hourly KPIs)
├── top_products/        (product performance)
├── sales_by_category/   (category breakdown)
└── _reports/            (processing reports)
```

## Makefile Commands

```bash
# Run complete pipeline
make lake-run

# Run individual stages
make lake-raw-to-staging
make lake-staging-to-curated
make lake-curated-to-consumption

# Verify data in MinIO
make lake-verify

# Show Delta table history (time travel demo)
make lake-history

# Export raw data
make lake-export-orders    # Trigger orders export
make lake-export-catalog   # Export catalog products
```

## Data Quality

### Validation Rules
- **Orders**: Non-null id, customer_id, status; total_cents >= 0
- **Order Items**: Non-null order_id, product_id; quantity > 0; unit_price_cents >= 0
- **Customers**: Non-null id, name, email
- **Products**: Non-null product_id, name, category; price_cents >= 0

### Deduplication
- Uses business keys (id, order_id, product_id)
- Keeps latest record when duplicates exist
- Deterministic ordering by run_id

### Quarantine
Rejected records are saved with:
- Original record data
- Rejection reason
- Dataset name
- Processing timestamp

## Customer Email Pseudonymization

Customer emails are pseudonymized in the Staging zone using HMAC-SHA256:

```python
hmac.new(
    PSEUDONYMIZATION_SECRET.encode(),
    email.lower().strip().encode(),
    hashlib.sha256
).hexdigest()[:32]
```

**Requirements:**
- `PSEUDONYMIZATION_SECRET` environment variable
- Secret NOT stored in Git
- Deterministic: same email → same hash across runs
- One-way: cannot reverse to original email

## Delta Lake Time Travel

All Staging, Curated, and Consumption tables support time travel:

```python
# Read current version
df = spark.read.format("delta").load(path)

# Read specific version
df_v0 = spark.read.format("delta").option("versionAsOf", 0).load(path)

# Read at specific timestamp
df_ts = spark.read.format("delta").option("timestampAsOf", "2024-01-15").load(path)

# View history
from delta import DeltaTable
dt = DeltaTable.forPath(spark, path)
dt.history().show()
```

## Historical vs Real-Time KPIs

| Source | Data | Latency | Use Case |
|--------|------|---------|----------|
| PostgreSQL `analytics` | Real-time events | Seconds | Today's live dashboard |
| MinIO Consumption | Historical batch | Hours | Yesterday's comparison |

### Dashboard Comparison API

```
GET /v1/dashboard/comparison?through_hour=11

{
  "through_hour": 11,
  "revenue": {
    "today": 108000,
    "yesterday": 100000,
    "change_percent": 8.0
  },
  "orders": {
    "today": 150,
    "yesterday": 140,
    "change_percent": 7.14
  },
  "yesterday_available": true,
  "yesterday_source": "historical"
}
```

## Environment Variables

```bash
# MinIO
MINIO_ROOT_USER=...
MINIO_ROOT_PASSWORD=...
LAKE_BUCKET=kmarket-lake

# Pseudonymization
PSEUDONYMIZATION_SECRET=...

# Spark
SPARK_WORKER_MEMORY=2G
SPARK_WORKER_CORES=2
```

## Running the Pipeline

1. Start infrastructure with lake and spark profiles:
   ```bash
   make up-all
   ```

2. Trigger raw data exports (or wait for scheduled batch):
   ```bash
   make lake-export-catalog
   # Orders export runs on schedule (batch.export.cron)
   ```

3. Run the pipeline:
   ```bash
   make lake-run
   ```

4. Verify results:
   ```bash
   make lake-verify
   make lake-history
   ```

5. Access dashboard comparison:
   ```bash
   curl http://localhost:8006/v1/dashboard/comparison
   ```

## Pipeline Dependencies

```
raw_to_staging.py
├── Requires: Raw JSONL files
├── Produces: Staging Delta tables
└── Reports: Quality metrics

staging_to_curated.py
├── Requires: Staging Delta tables
├── Produces: Curated Delta tables
└── Reports: Consistency checks

curated_to_consumption.py
├── Requires: Curated Delta tables
├── Produces: Consumption Delta tables
└── Reports: KPI calculations
```

## Troubleshooting

### No data in raw zone
Check that batch exports are enabled:
```yaml
# docker-compose.yml - orders-service
BATCH_EXPORT_ENABLED: "true"
BATCH_EXPORT_CRON: "0 0 2 * * *"
```

### Delta table not found
Run the pipeline stages in order:
```bash
make lake-raw-to-staging
make lake-staging-to-curated
make lake-curated-to-consumption
```

### Spark job fails
Check Spark logs:
```bash
docker compose logs spark-master
docker compose logs spark-worker
```
