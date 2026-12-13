package org.brilliant.identity;

/**
 * Integration boundary. Implement with a reviewed OAuth/OIDC library.
 * Exchange authorization code at the documented OpenAI token endpoint using exact redirect URI,
 * client ID, PKCE verifier, no secret; include resource only when approved.
 * Verify ID token with trusted issuer discovery/JWKS, signature algorithm, issuer,
 * audience/azp, exp, nonce and subject before returning. Never return unverified tokens.
 * Determine plan permission from actual granted token scopes, not callback or requested scopes.
 */
interface VerifiedOidc {
    Session exchangeAndVerify(String client, String redirect, String code, String verifier,
                              String nonce, boolean requestedPlan) throws Exception;
    final class Session {
        final String subject, serialized;
        Session(String subject, String serialized) { this.subject=subject; this.serialized=serialized; }
    }
}
