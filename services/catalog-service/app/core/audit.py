import logging

log = logging.getLogger("audit")


def audit(claims: dict, action: str, target: str, details: str = "") -> None:
    roles = ",".join(claims.get("roles", [])) or "-"
    log.info("AUDIT user=%s roles=%s action=%s cible=%s%s", claims.get("sub", "-"), roles, action, target,
             f" détails={details}" if details else "")


def changes(before: dict, after: dict, fields) -> str:
    out = []
    for f in fields:
        old, new = before.get(f), after.get(f)
        if old != new:
            if f in ("description", "attributes"):
                out.append(f"{f}: modifié")
            else:
                out.append(f"{f}: {old} → {new}")
    return ", ".join(out)
