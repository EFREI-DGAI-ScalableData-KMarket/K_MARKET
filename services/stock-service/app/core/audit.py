import logging

log = logging.getLogger("audit")


def audit(claims: dict, action: str, target: str, details: str = "") -> None:
    roles = ",".join(claims.get("roles", [])) or "-"
    log.info("AUDIT user=%s roles=%s action=%s cible=%s%s", claims.get("sub", "-"), roles, action, target,
             f" détails={details}" if details else "")

