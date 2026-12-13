package org.brilliant.identity;

import java.net.URI;

/**
 * Public values only; compile-time fail-closed until OpenAI registered and
 * reviewed a public native client, domain ownership & Android App Links.
 * The Windows dynamic_agent_client/localhost flow MUST NOT be copied here.
 */
public final class MobileConfig {
    private MobileConfig() {}

    public static final String CLIENT_ID = "";
    public static final String CALLBACK_URL = "https://unconfigured.invalid/oauth/callback";
    public static final boolean CLIENT_REGISTERED_AND_REVIEWED = false;
    public static final boolean APP_LINK_DOMAIN_VERIFIED = false;
    public static final boolean MOBILE_PLAN_USAGE_APPROVED = false;

    public static boolean loginConfigured() {
        if (!CLIENT_REGISTERED_AND_REVIEWED || !APP_LINK_DOMAIN_VERIFIED
                || !MOBILE_PLAN_USAGE_APPROVED || !CLIENT_ID.startsWith("oaiapp_")) return false;
        try {
            URI u = URI.create(CALLBACK_URL);
            return "https".equals(u.getScheme()) && u.getUserInfo() == null
                && u.getPort() == -1 && u.getHost() != null
                && !u.getHost().endsWith(".invalid")
                && "/oauth/callback".equals(u.getPath()) && u.getFragment() == null
                && u.getQuery() == null;
        } catch (IllegalArgumentException ex) {
            return false;
        }
    }

    public static void requireLiveApproval() {
        if (!loginConfigured()) throw new SecurityException(
            "Mobile OAuth disabled until registered public client, approved scopes and HTTPS App Link"
        );
    }
}
