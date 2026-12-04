# Définitions des KPI : contrat entre le temps réel et le lake

Les KPI de la Vue d'ensemble sont calculés deux fois : **aujourd'hui** par le flux (Spark Streaming → PostgreSQL `analytics`), **le passé jusqu'à hier** par le batch (lake → zone `consumption`). dashboard-service joint les deux pour afficher l'écart avec la veille. Pour que cet écart ait un sens, les deux couches appliquent **exactement** les règles ci-dessous. Toute modification se fait ici d'abord, puis des deux côtés.

## Règles communes

| # | Règle |
|---|---|
| R1 | **Fuseau** : Europe/Paris. Un « jour » va de 00:00 à 24:00, heure de Paris ; une « heure » est une heure locale. |
| R2 | **Rattachement** : une commande appartient au jour et à l'heure de sa **création** (`orders.created_at` = `occurred_at` de l'événement `order_placed`). |
| R3 | **Statuts « payée »** : `paid`, `preparing`, `shipped`, `delivered`. Une commande payée puis annulée (`paid → cancelled`, remboursée) **n'est plus comptée**. |
| R4 | **Montants** : `total_cents` de la commande (prix figés à la commande), en centimes. |
| R5 | **Comparaison avec la veille** : sur les **heures pleines terminées** des deux jours, aujourd'hui `[00:00, HH:00[` contre hier `[00:00, HH:00[` (HH = heure en cours). La valeur affichée en grand reste celle d'aujourd'hui jusqu'à maintenant ; seul l'écart s'arrête à la dernière heure pleine. Avant 01:00, pas de comparaison. |

## Les indicateurs

| KPI | Définition | Flux (`analytics.kpi_minute`) | Batch (`consumption.sales_hourly`) |
|---|---|---|---|
| Commandes | Commandes créées, tous statuts (refusées et en échec comprises) | `+1` par `order_placed` | `COUNT(*)` des commandes par heure de création |
| Commandes payées | Commandes dont le statut est « payée » (R3) | `+1` au passage à `paid`, `−1` au passage `paid → cancelled` | `COUNT(*)` des commandes au statut payé (R3) |
| Chiffre d'affaires | Somme des montants des commandes payées (R3, R4) | `+total_cents` au passage à `paid`, `−total_cents` au passage `paid → cancelled` | `SUM(total_cents)` des commandes au statut payé |
| Panier moyen | CA ÷ commandes payées | Calculé par dashboard-service | Calculé par dashboard-service (ne pas stocker un panier moyen par heure : une moyenne de moyennes est fausse) |
| Échecs de paiement | Commandes passées à `payment_failed` | `+1` au passage à `payment_failed` | `COUNT(*)` des commandes au statut `payment_failed` |

## Alertes d'activité (temps réel seulement, sans historique)

Calculées par le job temps réel à partir de `analytics.kpi_minute`, après chaque lot et toutes les 60 s
(`spark/streaming/activity_alerts.py`, table `analytics.activity_alerts`, une ligne par type).

| Alerte | Règle | Pourquoi deux seuils |
|---|---|---|
| Échecs de paiement | Sur les 5 dernières minutes : **au moins 3 refus** et **au moins 20 %** des paiements tentés (payées + refusées). | Un seul refus sur deux commandes ferait 50 % sans être une anomalie ; 3 refus sur 500 non plus. |
| Pic de commandes | Sur les 5 dernières minutes : **au moins 20 commandes** et **au moins 3 fois** la moyenne par 5 minutes de l'heure précédente. | Après une heure calme (moyenne 0), une poignée de commandes ne doit pas suffire. |

Une alerte s'éteint dès que la règle n'est plus vraie ; `raised_at` garde le début de l'alerte en cours.
Le panier abandonné n'est pas traité : il demande un flux d'événements de navigation (ajouts au panier) que le
prototype ne produit pas ; le panier vit dans le navigateur jusqu'à la commande.

## Écarts connus, acceptés

- **Le flux date le paiement, le batch date la création.** Le paiement suit la création de quelques secondes : l'écart n'existe qu'à la frontière d'une heure (une commande créée à 13:59:58 et payée à 14:00:03). Négligeable, documenté.
- **Annulation un autre jour que la création.** Le flux retire la commande au moment de l'annulation (aujourd'hui) ; le batch, recalculé chaque nuit, la retire du jour de sa création. Les totaux d'un jour peuvent donc différer de quelques commandes entre le soir (flux) et le lendemain (batch). Le batch fait foi pour l'historique.
- **Taux de rupture** : c'est un état (produits actifs à 0 ÷ produits actifs), pas un cumul. Il n'a pas d'historique tant qu'on n'en photographie pas un par heure ; sans cela, il s'affiche sans comparaison.

## Table du lake (écrite par `data-pipeline/batch/curated_to_consumption.py`, fonction `hourly_kpis`)

`consumption/sales_hourly` (Delta), une ligne par heure locale :

| Colonne | Type | Sens |
|---|---|---|
| `day` | date | Jour, Europe/Paris (R1) |
| `hour` | int (0–23) | Heure locale |
| `orders` | bigint | Commandes |
| `orders_paid` | bigint | Commandes payées (R3) |
| `revenue_cents` | bigint | CA (R3, R4) |
| `payments_failed` | bigint | Échecs de paiement |
| `computed_at` | timestamp | Fin du calcul (fraîcheur, catalogue) |

Clé : (`day`, `hour`). Recalcul : à chaque passage du pipeline, la table est recalculée en entier depuis curated (`overwrite`) : un rejeu ne crée pas de doublon, et chaque passage crée une version Delta (time travel). `sales_daily` applique les mêmes règles par jour (plus clients distincts et panier moyen du jour). Test : `data-pipeline/tests/test_consumption_kpis.py`.
