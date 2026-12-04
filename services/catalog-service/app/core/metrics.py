"""Métriques GraphQL par opération : tout passe par POST /v1/catalog, la métrique HTTP ne distingue donc pas une
lecture d'une mutation, ni une réussite d'un refus (GraphQL répond 200 avec ses erreurs dans le corps).

kmarket_graphql_operations_total{operation, outcome} : operation = query | mutation ; outcome = ok, ou le code
d'erreur renvoyé (FORBIDDEN, UNAUTHORIZED…), INVALID_QUERY pour une requête rejetée avant exécution,
INTERNAL pour une erreur inattendue sans code.
kmarket_graphql_operation_duration_seconds{operation} : durée de traitement.
Indicateurs du rôle catalog_manager dans Grafana (tableau « Streaming et rôles » du sujet).
"""
import time

from prometheus_client import Counter, Histogram
from strawberry.extensions import SchemaExtension

OPERATIONS = Counter("kmarket_graphql_operations_total", "Opérations GraphQL du catalogue", ["operation", "outcome"])
DURATION = Histogram("kmarket_graphql_operation_duration_seconds", "Durée des opérations GraphQL", ["operation"],
                     buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5))


class OperationMetrics(SchemaExtension):
    def on_operation(self):
        start = time.perf_counter()
        yield
        ctx = self.execution_context
        try:
            operation = ctx.operation_type.value          # « query » ou « mutation » (requête analysée)
        except Exception:                                 # requête illisible : pas de type d'opération
            operation = "unknown"
        invalid = bool(ctx.pre_execution_errors)          # requête mal écrite ou champ inconnu : rejetée avant exécution
        errors = ctx.pre_execution_errors if invalid else (ctx.result.errors if ctx.result is not None else None)
        if not errors:
            outcome = "ok"
        else:
            outcome = (errors[0].extensions or {}).get("code") or ("INVALID_QUERY" if invalid else "INTERNAL")
        OPERATIONS.labels(operation, outcome).inc()
        DURATION.labels(operation).observe(time.perf_counter() - start)
