package com.kmarket.authservice.controller;

import com.kmarket.authservice.entity.User;
import com.kmarket.authservice.exception.ApiException;
import com.kmarket.authservice.service.AuthService;
import com.kmarket.authservice.dto.LoginRequest;
import com.kmarket.authservice.dto.RefreshRequest;
import com.kmarket.authservice.dto.TokenPair;
import com.kmarket.authservice.dto.UserResponse;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.Authentication;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

import com.kmarket.authservice.security.JwtService;
import io.jsonwebtoken.Claims;
import io.jsonwebtoken.JwtException;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.RequestParam;

import java.util.List;

@RestController
@RequestMapping("/auth")
@RequiredArgsConstructor
public class AuthController {
    private final AuthService authService;
    private final JwtService jwtService;

    @PostMapping("/login")
    public TokenPair login(@Valid @RequestBody LoginRequest request) {
        return authService.login(request);
    }

    @PostMapping("/refresh")
    public TokenPair refresh(@Valid @RequestBody RefreshRequest request) {
        return authService.refresh(request.refreshToken());
    }

    @PostMapping("/token")
    public TokenPair token(@RequestHeader(name = "X-API-Key", required = false) String apiKey) {
        if (apiKey == null || apiKey.isBlank()) {
            throw ApiException.unauthorized("Missing X-API-Key header");
        }
        return authService.exchangeApiKey(apiKey);
    }

    // ForwardAuth de la gateway : signature, émetteur et expiration seulement (401).
    // Les rôles (403) restent contrôlés par chaque service. mode=optional : sans jeton, ça passe.
    @GetMapping("/verify")
    public ResponseEntity<Void> verify(
            @RequestHeader(name = "Authorization", required = false) String authorization,
            @RequestParam(name = "mode", defaultValue = "strict") String mode,
            @RequestParam(name = "roles", required = false) List<String> roles) {
        if (authorization == null || authorization.isBlank()) {
            if ("optional".equals(mode)) {
                return ResponseEntity.ok().build();
            }
            throw ApiException.unauthorized("Missing bearer token");
        }
        if (!authorization.startsWith("Bearer ")) {
            throw ApiException.unauthorized("Invalid Authorization header");
        }
        Claims claims;
        try {
            claims = jwtService.parse(authorization.substring("Bearer ".length()));
        } catch (JwtException | IllegalArgumentException ex) {
            throw ApiException.unauthorized("Invalid or expired token");
        }
        // roles=… : route réservée à certains rôles, contrôlée ici car Prometheus ne lit pas le JWT.
        if (roles != null && !roles.isEmpty()) {
            List<?> tokenRoles = claims.get("roles", List.class);
            if (tokenRoles == null || tokenRoles.stream().noneMatch(roles::contains)) {
                throw ApiException.forbidden("Insufficient role");
            }
        }
        return ResponseEntity.ok().build();
    }
    
    
    @PostMapping("/logout")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void logout(Authentication authentication) {
        if (authentication == null || authentication.getName() == null) {
            throw ApiException.unauthorized("Authentication required");
        }
        rejectServiceAccounts(authentication);
        authService.logout(Integer.valueOf(authentication.getName()));
    }

    @GetMapping("/me")
    public UserResponse me(Authentication authentication) {
        if (authentication == null || authentication.getName() == null) {
            throw ApiException.unauthorized("Authentication required");
        }
        rejectServiceAccounts(authentication);
        User user = authService.getById(Integer.valueOf(authentication.getName()));
        return UserResponse.from(user);
    }

    private void rejectServiceAccounts(Authentication authentication) {
        boolean isServiceAccount = authentication.getAuthorities().stream()
                .anyMatch(a -> "ROLE_service_account".equals(a.getAuthority()));
        if (isServiceAccount) {
            throw ApiException.forbidden("Service accounts cannot use this endpoint");
        }
    }
}

