"""Journal d'audit : une ligne par écriture réussie (sujet : pour l'admin, « chaque action est tracée dans les logs »).

Format commun à tous les services, pour retrouver une action avec un seul grep (docker compose logs … | grep AUDIT) :
    AUDIT user=12 roles=catalog_manager action=updateProduct cible=produit#12 détails=price_cents: 1990 → 19900
L'auteur vient du jeton JWT vérifié (sub, roles) : il ne peut pas être falsifié par l'appelant.
Les refus (401 / 403) sont journalisés à part, par app/core/security.py (« refus … »).
"""
import logging

log = logging.getLogger("audit")


def audit(claims: dict, action: str, target: str, details: str = "") -> None:
    roles = ",".join(claims.get("roles", [])) or "-"
    log.info("AUDIT user=%s roles=%s action=%s cible=%s%s", claims.get("sub", "-"), roles, action, target,
             f" détails={details}" if details else "")


def changes(before: dict, after: dict, fields) -> str:
    """« price_cents: 1990 → 19900, name: A → B » pour les champs qui ont changé (description et attributs abrégés)."""
    out = []
    for f in fields:
        old, new = before.get(f), after.get(f)
        if old != new:
            if f in ("description", "attributes"):
                out.append(f"{f}: modifié")
            else:
                out.append(f"{f}: {old} → {new}")
    return ", ".join(out)
