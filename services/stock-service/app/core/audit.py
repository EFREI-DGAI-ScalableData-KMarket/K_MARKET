"""Journal d'audit : une ligne par écriture réussie (sujet : pour l'admin, « chaque action est tracée dans les logs »).

Format commun à tous les services, pour retrouver une action avec un seul grep (docker compose logs … | grep AUDIT) :
    AUDIT user=4 roles=logistics action=setStock cible=produit#12/entrepôt#1 détails=quantité: 14 → 20
L'auteur vient du jeton JWT vérifié (sub, roles) : il ne peut pas être falsifié par l'appelant.
Les refus (401 / 403) sont journalisés à part, par app/core/security.py (« refus … »).
Service Stock : ajustements de stock, création / suppression de lignes, expéditions. Les étapes de la saga
(réserver, confirmer, libérer, compte technique d'orders-service) ne sont pas répétées ici : chaque commande
les laisse déjà dans inventory.reservations et dans les événements Kafka.
"""
import logging

log = logging.getLogger("audit")


def audit(claims: dict, action: str, target: str, details: str = "") -> None:
    roles = ",".join(claims.get("roles", [])) or "-"
    log.info("AUDIT user=%s roles=%s action=%s cible=%s%s", claims.get("sub", "-"), roles, action, target,
             f" détails={details}" if details else "")

