import logging

import jwt
from strawberry.types import Info

from app.core.config import settings
from app.core.errors import gql_error

log = logging.getLogger("security")

# Équipe et comptes techniques : voient tout le catalogue, archivés compris.
# customer et visiteur sans jeton : produits actifs seulement.
STAFF_ROLES = ("admin", "catalog_manager", "analyst", "logistics", "service_account")
WRITE_ROLES = ("catalog_manager", "admin")


def _deny(code: str, message: str, info: Info, claims: dict | None = None):
    claims = claims or {}
    action = f"{info.operation.operation.value} {info.field_name}"          # ex. « mutation createProduct »
    log.warning("refus %s user=%s roles=%s action=%s raison=%r", code, claims.get("sub", "-"),
                claims.get("roles", []), action, message)
    raise gql_error(code, message)


def _decode(header: str, info: Info) -> dict:
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        _deny("UNAUTHORIZED", "Jeton absent", info)
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        _deny("UNAUTHORIZED", "Jeton expiré", info)
    except jwt.InvalidTokenError:
        _deny("UNAUTHORIZED", "Jeton invalide", info)


def require_roles(info: Info, *allowed: str) -> dict:
    claims = _decode(info.context["request"].headers.get("authorization", ""), info)
    if not set(claims.get("roles", [])) & set(allowed):
        _deny("FORBIDDEN", f"Rôle requis : {', '.join(allowed)}", info, claims)
    return claims


def optional_claims(info: Info) -> dict | None:
    header = info.context["request"].headers.get("authorization", "")
    return _decode(header, info) if header else None


def sees_archived(info: Info) -> bool:
    claims = optional_claims(info)
    return claims is not None and bool(set(claims.get("roles", [])) & set(STAFF_ROLES))