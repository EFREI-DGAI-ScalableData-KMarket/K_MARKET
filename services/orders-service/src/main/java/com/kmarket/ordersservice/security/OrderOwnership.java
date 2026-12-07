package com.kmarket.ordersservice.security;

import com.kmarket.ordersservice.exception.ApiException;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.GrantedAuthority;
import org.springframework.stereotype.Component;

import java.util.Set;

@Component
public class OrderOwnership {
    private static final Set<String> PRIVILEGED_AUTHORITIES =
            Set.of("ROLE_admin", "ROLE_analyst", "ROLE_logistics", "ROLE_service_account");

    private static final Set<String> CREATE_FOR_OTHERS_AUTHORITIES =
            Set.of("ROLE_admin", "ROLE_service_account");

    public void assertCanCreateFor(Authentication authentication, Integer customerId) {
        if (hasAnyAuthority(authentication, CREATE_FOR_OTHERS_AUTHORITIES)) {
            return;
        }
        if (customerId == null) {
            throw ApiException.badRequest("customer_id is required");
        }

        Integer subjectId = parseSubjectId(authentication);
        if (subjectId == null || !subjectId.equals(customerId)) {
            throw ApiException.forbidden(
                    "You can only create orders for your own account");
        }
    }

    public void assertCanRead(Authentication authentication, Integer ownerCustomerId) {
        if (isPrivileged(authentication)) {
            return;
        }
        Integer subjectId = parseSubjectId(authentication);
        if (subjectId == null || !subjectId.equals(ownerCustomerId)) {
            throw ApiException.notFound("You can only see your own orders");
        }
    }

    public void assertCanReadOrNotFound(Authentication authentication, Integer ownerCustomerId, int orderId) {
        if (isPrivileged(authentication)) {
            return;
        }
        Integer subjectId = parseSubjectId(authentication);
        if (subjectId == null || !subjectId.equals(ownerCustomerId)) {
            throw ApiException.notFound("Order " + orderId + " not found");
        }
    }

    public boolean isPrivileged(Authentication authentication) {
        return hasAnyAuthority(authentication, PRIVILEGED_AUTHORITIES);
    }

    private boolean hasAnyAuthority(Authentication authentication, Set<String> wanted) {
        if (authentication == null) {
            return false;
        }
        for (GrantedAuthority authority : authentication.getAuthorities()) {
            if (wanted.contains(authority.getAuthority())) {
                return true;
            }
        }
        return false;
    }

    public Integer parseSubjectId(Authentication authentication) {
        if (authentication == null || authentication.getName() == null) {
            return null;
        }
        try {
            return Integer.valueOf(authentication.getName());
        } catch (NumberFormatException ex) {
            return null;
        }
    }
}
