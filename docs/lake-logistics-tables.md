# Tables Logistique de la zone consumption : contrat entre le lake et dashboard-service

`GET /v1/dashboard/logistics` (contrat : `contracts/dashboard.openapi.yaml`) lit **trois tables Delta** dans `s3://kmarket-lake/consumption/`. Le service ne calcule rien : il lit, met en forme et sert l'onglet Logistique. Si une colonne change ici, elle change aussi dans `services/dashboard-service/app/repositories/lake.py`.

Tables écrites par `data-pipeline/batch/logistics_pipeline.py` (`make lake-logistics`, aussi lancé par `make lake-run` et par le scheduler), testé par `data-pipeline/tests/test_logistics_pipeline.py` (`make test-spark`). Les tables `consumption` ci-dessous sont le contrat avec dashboard-service.

| Zone | Tables (Delta) |
|---|---|
| raw | `raw/kafka/` (streaming), `raw/inventory/warehouses/` (export de stock-service) |
| staging | `staging/inventory/warehouses`, `stock_events`, `shipment_events` ; refus dans `staging/quarantine/<jeu>/run_id=…` ; rapport `staging/_quality_reports/run_id=…_logistics` |
| curated | `curated/inventory/warehouses`, `stock_movements` (chaque mouvement et les unités qu'il ajoute ou retire), `shipments` (statut courant) |
| consumption | `warehouse_fill`, `warehouse_fill_hourly`, `shipments_by_status` |

## D'où viennent les données

| Donnée | Source | Entrée dans le lake |
|---|---|---|
| Mouvements de stock | Kafka `inventory.stock-changed`, événements `stock_changed` (`product_id`, `warehouse_id`, `quantity` = quantité après le mouvement, `reason`, `occurred_at`, `event_id`). Le stock de départ de **chaque produit dans chaque entrepôt** est publié par le seed (`reason` = `initial`), comme stock-service le fait à la création d'un produit. Ignorer les événements `warehouse_snapshot` (total par entrepôt, pour le job temps réel) | `raw/kafka/` (`make raw-ingest`) |
| Expéditions | Kafka `inventory.shipment-status-changed` (`shipment_id`, `order_id`, `warehouse_id`, `status`, `previous_status`, `occurred_at`, `event_id`). Le seed publie le statut courant de chacune de ses expéditions, daté de sa dernière étape | `raw/kafka/` (`make raw-ingest`) |
| Entrepôts (nom, capacité) | Table `inventory.warehouses` | `raw/inventory/warehouses/snapshot_date=…/run_….jsonl`, exporté par stock-service au démarrage puis chaque nuit à 2 h UTC (`make lake-export-warehouses` pour le faire tout de suite) ; le pipeline lit le dernier export |

## Zone raw : les événements Kafka (`spark/streaming/raw_ingest.py`)

Le job copie les deux topics tels quels, un lot par minute, en JSON (une ligne par événement) :

```
raw/kafka/topic=inventory.stock-changed/event_date=2026-12-02/part-….json
raw/kafka/topic=inventory.shipment-status-changed/event_date=2026-12-02/part-….json
raw/kafka/_spark_metadata/          ← fichiers validés de chaque lot (exactement une fois)
```

| Colonne | Contenu |
|---|---|
| `payload` | Le message Kafka, texte JSON non modifié : à parser en staging avec le contrat `contracts/kafka-events-inventory.md` |
| `event_key` | Clé Kafka (`warehouse_id`) |
| `partition`, `offset` | Position dans Kafka (unique par topic : utile pour tracer un doublon) |
| `kafka_timestamp` | Arrivée dans Kafka |
| `ingested_at` | Écriture dans le lake |
| `topic`, `event_date` | Colonnes de partition (dossiers) ; `event_date` = jour d'arrivée dans Kafka, à Paris |

**Lire le dossier, jamais un motif** : `spark.read.json("s3a://kmarket-lake/raw/kafka")`, puis filtrer
sur `topic` (et `event_date` pour un rechargement incrémental). Un motif (`…/topic=*/event_date=*/*.json`)
contourne `_spark_metadata` et peut lire les fichiers d'un lot interrompu, donc des doublons.

Raw garde tout : les doublons d'`event_id` (livraison « au moins une fois ») et les événements
`warehouse_snapshot` s'enlèvent en staging.

## 1. `consumption/warehouse_fill` : état courant

Une ligne par entrepôt. Recalculée en entier à chaque passage (`overwrite`) : chaque calcul crée une version Delta, ce qui sert la démo du **time-travel** (« le remplissage avant le réapprovisionnement »).

| Colonne | Type | Calcul |
|---|---|---|
| `warehouse_id` | int | Clé |
| `warehouse_name` | string | Export des entrepôts |
| `used_units` | bigint | Somme, sur tous les produits, de la **dernière** quantité connue par (produit, entrepôt) : dernier `quantity` par (`product_id`, `warehouse_id`) selon `occurred_at` |
| `capacity_units` | int | Export des entrepôts |
| `fill_rate` | double | `used_units / capacity_units` (0 à 1) |
| `status` | string | `near_full` si `fill_rate > 0.90`, sinon `normal` |
| `measured_at` | timestamp | `occurred_at` du dernier mouvement pris en compte pour cet entrepôt |
| `computed_at` | timestamp | Fin du calcul |

Le taux est **calculé** dans le lake (stock ÷ capacité), pas recopié depuis le champ `warehouse_used_units` des événements : c'est ce que demande le sujet (« un calcul donne le taux de remplissage »).

## 2. `consumption/warehouse_fill_hourly` : historique

Une ligne par entrepôt et par heure de Paris, de son premier mouvement à l'heure en cours (31 derniers jours). Clé : (`day`, `hour`, `warehouse_id`). Recalculée en entier (`overwrite`) : un rejeu ne crée pas de doublon. Une heure sans mouvement garde la valeur de l'heure précédente.

| Colonne | Type | Calcul |
|---|---|---|
| `day` | date | Jour, Europe/Paris |
| `hour` | int (0–23) | Heure locale |
| `warehouse_id` | int | |
| `fill_rate` | double | Taux à la fin de l'heure (dernière valeur connue dans l'heure) |
| `used_units` | bigint | Idem |
| `capacity_units` | int | Export des entrepôts |
| `computed_at` | timestamp | Fin du calcul |

L'API en lit les 24 dernières heures.

## 3. `consumption/shipments_by_status` : répartition des expéditions

Cette table reste calculée dans le lake (analyse, catalogue de données), mais l'écran ne l'affiche plus : les comptes par statut de l'onglet Logistique viennent du service Stock, comme la liste des expéditions, pour que les deux soient toujours d'accord.

Une ligne par entrepôt et par statut, état courant. Réécrite à chaque calcul.

| Colonne | Type | Calcul |
|---|---|---|
| `warehouse_id` | int | |
| `status` | string | `preparing`, `shipped` ou `delivered` |
| `shipments` | bigint | Nombre d'expéditions dont le **dernier** statut connu est celui-ci (dédoublonnage par `event_id`, dernier `occurred_at` par `shipment_id`) |
| `computed_at` | timestamp | Fin du calcul |

Un statut sans expédition peut être absent : l'API complète par 0.

## Qualité (zone staging, avant ces calculs)

- Pas de vide : `warehouse_id`, `product_id`, `quantity`, `status`, `occurred_at`.
- Valeurs normales : `quantity >= 0` ; `status` parmi les trois valeurs ; `warehouse_id` présent dans l'export des entrepôts ; `capacity_units > 0`.
- Doublons : un seul événement par `event_id` (le relais outbox livre « au moins une fois »).
- Lignes refusées : `staging/quarantine/<jeu>/run_id=…` avec le motif (`_reject_reason` : « quantité manquante ou négative », « entrepôt inconnu », « statut inconnu »…), comptées par motif dans le rapport de qualité.
- Les événements `warehouse_snapshot` du topic stock servent au temps réel : ils sont laissés de côté, pas refusés.

## Fraîcheur

Le sujet vise, pour logistics, une latence événement → écran p95 < 5 s, en précisant que ces cibles sont à adapter à la machine. Le chemin du lake (raw-ingest, un lot par minute, puis le pipeline toutes les 10 min) ne peut pas tenir cette cible : l'état courant des entrepôts vient donc du job temps réel (Kafka → Spark → `analytics.warehouse_fill`, mesuré par l'alerte Prometheus StreamSlow), comme les alertes de saturation de la vue d'ensemble. Le lake fournit ce qui n'a pas besoin d'être immédiat : l'historique sur 24 h (l'heure en cours prend la valeur du flux). L'onglet affiche les deux fraîcheurs : `live_as_of` (flux) et `data_as_of` (lake). Flux arrêté : les cartes reprennent le dernier calcul du lake (`fill_source` = `lake`).
