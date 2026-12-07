package com.kmarket.authservice.security;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.GrantedAuthority;

import java.util.stream.Collectors;

/**
 * Journal d'audit : une ligne par écriture réussie (sujet : pour l'admin, « chaque action est tracée dans les logs »).
 *
 * <p>Même format que les services Python, pour retrouver une action avec un seul grep
 * ({@code docker compose logs auth-service | grep AUDIT}) :
 * {@code AUDIT user=1 roles=admin action=createUser cible=utilisateur#7 détails=rôles [2]}.
 * L'auteur vient du jeton JWT vérifié ({@code sub}, rôles).
 * </p>
 */
public final class AuditLog {

    private static final Logger log = LoggerFactory.getLogger("audit");

    private AuditLog() {
    }

    public static void record(Authentication auth, String action, String target, String details) {
        String user = auth == null || auth.getName() == null ? "-" : auth.getName();
        String roles = auth == null ? "-" : auth.getAuthorities().stream()
                .map(GrantedAuthority::getAuthority)
                .map(a -> a.startsWith("ROLE_") ? a.substring(5) : a)
                .collect(Collectors.joining(","));
        write(user, roles.isEmpty() ? "-" : roles, action, target, details);
    }

    private static void write(String user, String roles, String action, String target, String details) {
        log.info("AUDIT user={} roles={} action={} cible={}{}", user, roles, action, target,
                details == null || details.isBlank() ? "" : " détails=" + details);
    }
}
