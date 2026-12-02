.PHONY: help up up-lake up-stream up-spark up-lake-stream up-all down reset reset-all seed reseed logs orders-logs orders-events payment-logs psql mongo explain backup restore-test kafka spark minio mc mc-ls mc-up share-minio traffic kafka-tail fix-net test-catalog test-stock migrate migrate-orders-outbox migrate-inventory-outbox migrate-idempotency-hash migrate-order-items-product-name migrate-order-status-rejected spark-submit spark-logs spark-restart realtime raw-ingest test-spark raw-to-staging reset-checkpoints lake-raw-to-staging lake-staging-to-curated lake-curated-to-consumption lake-run lake-verify lake-history lake-export-orders lake-export-catalog
help:            ## Liste les commandes
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-13s %s\n", $$1, $$2}'

.env:
	@echo "Fichier .env absent : cp .env.example .env, puis remplacez les valeurs." && exit 1

# --- Démarrage par profil -------------------------------------------------
# Recette commune : démarre la pile puis applique les migrations idempotentes
# (ex. création de orders.outbox sur une base déjà initialisée). $(1) = profils.
define compose_up
	docker compose $(1) up -d --build
	$(MAKE) migrate
endef

SPARK_SUBMIT = docker compose exec spark-master /opt/spark/bin/spark-submit \
	--master spark://spark-master:7077 \
	--conf spark.jars.ivy=/tmp/.ivy2 \
	--packages org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.9
# Jobs qui lisent ou écrivent MinIO (s3a) : hadoop-aws de la version du Hadoop livré avec Spark 3.5 (3.3.4 ;
# vérifier : docker compose exec spark-master ls /opt/spark/jars | grep hadoop-client).
SPARK_SUBMIT_LAKE = docker compose exec spark-master /opt/spark/bin/spark-submit \
	--master spark://spark-master:7077 \
	--conf spark.jars.ivy=/tmp/.ivy2 \
	--packages org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.9,org.apache.hadoop:hadoop-aws:3.3.4
# Plusieurs jobs partagent le worker (4 cœurs, 2 Go) : chacun plafonne ses cœurs et sa mémoire, sinon le
# premier lancé prend tout et les suivants restent en attente (WAITING dans http://localhost:8081).
PYTHON ?= python3
CHECKPOINTS_DIR = /opt/spark-checkpoints

up: .env         ## Démarre les bases + seed (rien d'autre)
	$(call compose_up,)

up-lake: .env    ## Démarre les bases + seed + MinIO (Data Lake)
	$(call compose_up,--profile lake)

up-stream: .env  ## Démarre les bases + seed + Kafka (streaming)
	$(call compose_up,--profile stream)

up-spark: .env   ## Démarre les bases + seed + Spark
	$(call compose_up,--profile spark)

up-lake-stream: .env  ## Bases + seed + MinIO + Kafka
	$(call compose_up,--profile lake --profile stream)

up-all: .env     ## Démarre tout (bases + seed + MinIO + Kafka + Spark)
	$(call compose_up,--profile lake --profile stream --profile spark)

down:            ## Arrête les conteneurs (les données sont conservées)
	docker compose --profile lake --profile stream --profile spark down

reset: .env      ## Supprime les volumes et réinitialise tout (scripts d'init + seed)
	docker compose --profile lake --profile stream --profile spark down -v
	$(call compose_up,)

reset-all: .env  ## Réinitialise tout (bases + MinIO + Kafka + Spark)
	docker compose --profile lake --profile stream --profile spark down -v
	$(call compose_up,--profile lake --profile stream --profile spark)

seed: .env       ## Relance le seed (ne fait rien si les bases sont déjà peuplées)
	docker compose run --rm seed

ORDERS ?= 20000
reseed: .env     ## Vide les tables et regénère tout (make reseed ORDERS=500000)
	docker compose run --rm seed --reset --orders $(ORDERS)

logs:            ## Affiche les logs du seed
	docker compose logs seed

orders-logs:     ## Affiche les logs du service Commandes (+ relais outbox si lancé)
	docker compose logs -f orders-service orders-outbox-relay

orders-events:   ## Événements Kafka de Commandes en direct (topic orders.events)
	$(MAKE) kafka-tail TOPIC=orders.events

payment-logs:    ## Affiche les logs du service Paiement
	docker compose logs -f payment-service

psql:            ## Ouvre psql en superutilisateur
	docker compose exec postgres psql -U postgres -d kmarket

mongo:           ## Ouvre mongosh sur la base kmarket
	docker compose exec mongo sh -c 'mongosh -u root -p "$$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin kmarket'

kafka:           ## Liste les topics Kafka (console web : http://localhost:8080)
	docker compose exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --list

spark:           ## Ouvre un shell Spark sur le master (console web : http://localhost:8081)
	docker compose exec spark-master /opt/spark/bin/spark-shell --master spark://spark-master:7077

minio:           ## Ouvre un shell mc dans le conteneur MinIO (console web : http://localhost:9001)
	docker compose exec minio sh

mc:              ## Client S3 mc : passer la commande dans ARGS (make mc ARGS="ls local/kmarket-lake")
	docker compose run --rm mc $(ARGS)

spark-restart: .env  ## Recrée Spark Master après modification de Docker Compose
	docker compose --profile spark up -d \
		--no-deps --force-recreate spark-master

mc: .env  ## Exécute une commande MinIO Client
	docker compose --profile lake run --rm mc $(ARGS)

mc-ls: .env  ## Liste les fichiers du Data Lake MinIO
	docker compose --profile lake run --rm mc ls --recursive local/kmarket-lake

mc-up: .env  ## Envoie un fichier vers MinIO
	docker compose --profile lake run --rm mc cp /data-in/$(FILE) local/kmarket-lake/$(DEST)

share-minio:     ## Partage MinIO sur Internet via tunnel SSH, sans VPN (make share-minio ; ou MODE=console)
	./scripts/share-minio.sh $(MODE)

explain:         ## Démo EXPLAIN avant/après index (après make reseed ORDERS=500000)
	docker compose exec -T postgres psql -U postgres -d kmarket -X < data/demo/explain.sql

# --- Migrations (idempotentes) sur une base déjà initialisée --------------
# Les scripts data/postgres/*.sql ne tournent qu'au premier démarrage (volume vide).
# Ces migrations ajoutent ce qui manque aux bases existantes et sont rejouables.
migrate: .env    ## Applique toutes les migrations idempotentes (lancé aussi par `make up`)
	$(MAKE) migrate-orders-outbox
	$(MAKE) migrate-inventory-outbox
	$(MAKE) migrate-idempotency-hash
	$(MAKE) migrate-order-items-product-name
	$(MAKE) migrate-order-status-rejected

migrate-orders-outbox: .env  ## Crée orders.outbox + droits si absents (transactional outbox)
	@echo "Attente de PostgreSQL..."
	@until docker compose exec -T postgres pg_isready -U postgres -d kmarket -q; do sleep 1; done
	docker compose exec -T postgres psql -U postgres -d kmarket -v ON_ERROR_STOP=1 -X \
	  < data/postgres/migrations/2026_add_orders_outbox.sql

migrate-inventory-outbox: .env  ## Crée inventory.outbox + droits si absents (sinon /stock/reserve -> 500)
	@echo "Attente de PostgreSQL..."
	@until docker compose exec -T postgres pg_isready -U postgres -d kmarket -q; do sleep 1; done
	docker compose exec -T postgres psql -U postgres -d kmarket -v ON_ERROR_STOP=1 -X \
	  < data/postgres/migrations/2026_add_inventory_outbox.sql

migrate-idempotency-hash: .env  ## Ajoute idempotency_keys.request_hash si absent (même clé + requête différente -> 409)
	@echo "Attente de PostgreSQL..."
	@until docker compose exec -T postgres pg_isready -U postgres -d kmarket -q; do sleep 1; done
	docker compose exec -T postgres psql -U postgres -d kmarket -v ON_ERROR_STOP=1 -X \
	  < data/postgres/migrations/2026_add_idempotency_request_hash.sql

migrate-order-items-product-name: .env  ## Ajoute order_items.product_name si absent (GET /orders n'appelle plus le Catalogue)
	@echo "Attente de PostgreSQL..."
	@until docker compose exec -T postgres pg_isready -U postgres -d kmarket -q; do sleep 1; done
	docker compose exec -T postgres psql -U postgres -d kmarket -v ON_ERROR_STOP=1 -X \
	  < data/postgres/migrations/2026_add_order_items_product_name.sql

migrate-order-status-rejected: .env  ## Ajoute le statut 'rejected' (stock insuffisant) à orders.orders
	@echo "Attente de PostgreSQL..."
	@until docker compose exec -T postgres pg_isready -U postgres -d kmarket -q; do sleep 1; done
	docker compose exec -T postgres psql -U postgres -d kmarket -v ON_ERROR_STOP=1 -X \
	  < data/postgres/migrations/2026_add_order_status_rejected.sql

backup:          ## Sauvegarde PostgreSQL + MongoDB dans backups/
	./scripts/backup.sh

restore-test:    ## Restaure la dernière sauvegarde dans des bases de test et compare
	./scripts/restore-test.sh

fix-net:         ## Codespace : autorise le trafic entre conteneurs (règle iptables-legacy)
	sudo iptables-legacy -C FORWARD -i br-+ -o br-+ -j ACCEPT 2>/dev/null || \
	sudo iptables-legacy -I FORWARD -i br-+ -o br-+ -j ACCEPT

test-stock: .env   ## Tests d'intégration du service Stock (pile lancée + seed requis)
	@set -a && . ./.env && set +a && python -m pytest services/stock-service/tests -v -p no:cacheprovider


test-catalog: .env   ## Tests d'intégration du service Catalogue (pile lancée + seed requis)
	@set -a && . ./.env && set +a && python -m pytest services/catalog-service/tests -v -p no:cacheprovider

kafka-tail:      ## Événements Kafka en direct (make kafka-tail TOPIC=inventory.shipment-status-changed)
	docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 \
	  --topic $(or $(TOPIC),inventory.stock-changed) --from-beginning --property print.key=true

traffic: .env
	@set -a && . ./.env && set +a && $(PYTHON) scripts/traffic.py --duration $(or $(DURATION),120) --rps $(or $(RPS),10) $(if $(SALES),--sales) $(if $(HOT),--hot $(HOT))
realtime:        ## Lance le job Spark temps réel (Kafka -> schéma analytics)
	$(SPARK_SUBMIT) --conf spark.cores.max=2 /opt/spark-apps/streaming/realtime.py

reset-checkpoints: ## Supprime les checkpoints Spark Streaming (tous, ou un seul : make reset-checkpoints NAME=kpi_orders)
	docker compose exec spark-master sh -c 'rm -rf $(CHECKPOINTS_DIR)/$(if $(NAME),$(NAME),*)'
	@echo "Checkpoints restants :"
	@docker compose exec spark-master ls -la $(CHECKPOINTS_DIR)

raw-ingest:      ## Lance l'ingestion streaming Kafka -> MinIO raw/kafka (stock, expéditions), dans un 2e terminal
	$(SPARK_SUBMIT_LAKE) --conf spark.cores.max=1 --conf spark.executor.memory=512m \
		/opt/spark-apps/streaming/raw_ingest.py

raw-to-staging:  ## Batch raw -> staging (contrôles, quarantaine) : data-pipeline/batch/raw_to_staging.py
	$(SPARK_SUBMIT_LAKE) --conf spark.cores.max=1 --conf spark.executor.memory=512m \
		/opt/spark/jobs/batch/raw_to_staging.py

test-spark:      ## Teste raw_ingest.py en local dans spark-master (sans Kafka ni MinIO)
	docker compose exec spark-master /opt/spark/bin/spark-submit --master "local[2]" /opt/spark-apps/tests/test_raw_ingest.py

migrate-analytics: .env  ## Crée le schéma analytics et le rôle analytics_svc (résultats de Spark), rejouable
	@until docker compose exec -T postgres pg_isready -U postgres -d kmarket -q; do sleep 1; done
	@set -a && . ./.env && set +a && docker compose exec -T postgres psql -U postgres -d kmarket -X \
	  	  -v analytics_password="$$ANALYTICS_DB_PASSWORD" -v dashboard_password="$$DASHBOARD_DB_PASSWORD" < data/postgres/migrations/2026_add_analytics.sql


test-dashboard: .env  ## Tests d'intégration du service Dashboard (pile lancée)
	@set -a && . ./.env && set +a && python -m pytest services/dashboard-service/tests -q

# --- Data Lake Pipeline Commands ---

SPARK_LAKE_SUBMIT = docker compose exec spark-master /opt/spark/bin/spark-submit \
	--master spark://spark-master:7077 \
	--conf spark.jars.ivy=/tmp/.ivy2 \
	--jars /opt/spark/jars/delta/delta-spark_2.12-3.3.0.jar,/opt/spark/jars/delta/delta-storage-3.3.0.jar,/opt/spark/jars/delta/hadoop-aws-3.3.4.jar,/opt/spark/jars/delta/aws-java-sdk-bundle-1.12.262.jar \
	--conf spark.sql.extensions=io.delta.sql.DeltaSparkSessionExtension \
	--conf spark.sql.catalog.spark_catalog=org.apache.spark.sql.delta.catalog.DeltaCatalog

lake-raw-to-staging: .env  ## Raw → Staging: validate, deduplicate, pseudonymize, write Delta tables
	$(SPARK_LAKE_SUBMIT) /opt/spark/jobs/batch/raw_to_staging.py

lake-staging-to-curated: .env  ## Staging → Curated: business transformations
	$(SPARK_LAKE_SUBMIT) /opt/spark/jobs/batch/staging_to_curated.py

lake-curated-to-consumption: .env  ## Curated → Consumption: historical KPI calculations
	$(SPARK_LAKE_SUBMIT) /opt/spark/jobs/batch/curated_to_consumption.py

lake-run: .env  ## Run complete Data Lake pipeline (Raw → Staging → Curated → Consumption)
	@echo "Starting Data Lake pipeline..."
	$(MAKE) lake-raw-to-staging || (echo "Raw → Staging FAILED"; exit 1)
	@echo "Raw → Staging completed"
	$(MAKE) lake-staging-to-curated || (echo "Staging → Curated FAILED"; exit 1)
	@echo "Staging → Curated completed"
	$(MAKE) lake-curated-to-consumption || (echo "Curated → Consumption FAILED"; exit 1)
	@echo "Data Lake pipeline completed successfully!"

lake-verify: .env  ## Verify Data Lake objects in MinIO
	@echo "Verifying Data Lake structure..."
	docker compose run --rm mc ls local/${LAKE_BUCKET:-kmarket-lake}/raw/ || echo "No raw data"
	docker compose run --rm mc ls local/${LAKE_BUCKET:-kmarket-lake}/staging/ || echo "No staging data"
	docker compose run --rm mc ls local/${LAKE_BUCKET:-kmarket-lake}/curated/ || echo "No curated data"
	docker compose run --rm mc ls local/${LAKE_BUCKET:-kmarket-lake}/consumption/ || echo "No consumption data"

lake-history: .env  ## Show Delta table history (time travel demo)
	@echo "Delta Lake version history for curated/orders..."
	docker compose exec spark-master /opt/spark/bin/spark-shell \
		--jars /opt/spark/jars/delta/delta-spark_2.12-3.3.0.jar,/opt/spark/jars/delta/delta-storage-3.3.0.jar,/opt/spark/jars/delta/hadoop-aws-3.3.4.jar,/opt/spark/jars/delta/aws-java-sdk-bundle-1.12.262.jar \
		--conf spark.sql.extensions=io.delta.sql.DeltaSparkSessionExtension \
		--conf spark.sql.catalog.spark_catalog=org.apache.spark.sql.delta.catalog.DeltaCatalog \
		-I /opt/spark/jobs/batch/show_delta_history.scala 2>/dev/null || echo "Run lake-run first to create Delta tables"

lake-export-orders: .env  ## Trigger manual export of orders data to Raw zone
	@echo "Triggering orders export (requires orders-service with batch.export.enabled=true)..."
	curl -X POST http://localhost:8001/v1/actuator/scheduledtasks 2>/dev/null || \
		echo "Manual trigger not available. Exports run on schedule (batch.export.cron)."

lake-export-catalog: .env  ## Export catalog products to Raw zone
	@set -a && . ./.env && set +a && \
		MONGO_URI="mongodb://root:$$MONGO_ROOT_PASSWORD@localhost:27017/?authSource=admin" \
		MINIO_ENDPOINT="localhost:9000" \
		MINIO_ACCESS_KEY="$$MINIO_ROOT_USER" \
		MINIO_SECRET_KEY="$$MINIO_ROOT_PASSWORD" \
		python services/catalog-service/app/batch/catalog_raw_export.py

