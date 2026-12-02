# Tables Logistique de la zone consumption : contrat entre le lake et dashboard-service

`GET /v1/dashboard/logistics` (contrat : `contracts/dashboard.openapi.yaml`) lit **trois tables Delta** dans `s3://kmarket-lake/consumption/`. Le service ne calcule rien : il lit, met en forme et sert l'onglet Logistique. Si une colonne change ici, elle change aussi dans `services/dashboard-service/app/repositories/lake.py`.

Proposition à valider par Emmy (propriétaire des jobs du lake). Les noms des zones en amont (`staging`, `curated`) sont indicatifs ; seules les tables `consumption` ci-dessous sont un contrat.

## D'où viennent les données

| Donnée | Source | Entrée dans le lake |
|---|---|---|
| Mouvements de stock | Kafka `inventory.stock-changed`, événements `stock_changed` (`product_id`, `warehouse_id`, `quantity` = quantité après le mouvement, `reason`, `occurred_at`, `event_id`). Le stock de départ de **chaque produit dans chaque entrepôt** est publié par le seed (`reason` = `initial`), comme stock-service le fait à la création d'un produit. Ignorer les événements `warehouse_snapshot` (total par entrepôt, pour le job temps réel) | `raw/kafka/` (`make raw-ingest`) |
| Expéditions | Kafka `inventory.shipment-status-changed` (`shipment_id`, `order_id`, `warehouse_id`, `status`, `previous_status`, `occurred_at`, `event_id`). Le seed publie le statut courant de chacune de ses expéditions, daté de sa dernière étape | `raw/kafka/` (`make raw-ingest`) |
| Entrepôts (nom, capacité) | Table `inventory.warehouses` (4 lignes) | Export batch vers `raw` (comme les commandes), avec un rôle PostgreSQL en lecture seule |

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

Une ligne par entrepôt. Réécrite à chaque calcul (`MERGE` sur `warehouse_id`) : chaque calcul crée une version Delta, ce qui sert la démo du **time-travel** (« le remplissage avant le réapprovisionnement »).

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

Une ligne par entrepôt et par heure. Clé : (`day`, `hour`, `warehouse_id`). `MERGE` : un recalcul ne crée pas de doublon.

| Colonne | Type | Calcul |
|---|---|---|
| `day` | date | Jour, Europe/Paris |
| `hour` | int (0–23) | Heure locale |
| `warehouse_id` | int | |
| `fill_rate` | double | Taux à la fin de l'heure (dernière valeur connue dans l'heure) |
| `used_units` | bigint | Idem |
| `computed_at` | timestamp | Fin du calcul |

L'API en lit les 24 dernières heures.

## 3. `consumption/shipments_by_status` : répartition des expéditions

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
- Lignes refusées : `staging/quarantine/<jeu>` avec le motif, comptées dans le rapport de qualité.

## Fraîcheur

Le sujet vise, pour logistics, une latence événement → écran p95 < 5 s, en précisant que ces cibles sont à adapter à la machine. Avec un calcul toutes les 30 à 60 s, la latence se mesure (`measured_at` → `computed_at`) et se justifie dans l'ADR. L'onglet affiche `data_as_of` pour que l'utilisateur sache de quand datent les chiffres.
