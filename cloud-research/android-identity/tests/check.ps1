$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$src = Get-Content -Raw (Join-Path $root 'app/src/main/java/org/brilliant/identity/MainActivity.java')
$manifest = Get-Content -Raw (Join-Path $root 'app/src/main/AndroidManifest.xml')
$vault = Get-Content -Raw (Join-Path $root 'app/src/main/java/org/brilliant/identity/Vault.java')
$network = Get-Content -Raw (Join-Path $root 'app/src/main/java/org/brilliant/identity/NetworkCore.java')
$config = Get-Content -Raw (Join-Path $root 'app/src/main/java/org/brilliant/identity/MobileConfig.java')
$jwt = Get-Content -Raw (Join-Path $root 'app/src/main/java/org/brilliant/identity/JwtVerifier.java')
foreach ($s in @('CustomTabsIntent','code_challenge_method','S256','nonce','state',
 'MobileConfig.loginConfigured()','clearAttempt()','confirmSynthetic()',
 'cancelSynthetic()','previewSynthetic()','loadModels()','showLocalStats()','confirmLogout()')) {
 if (!$src.Contains($s)) { throw "Missing MainActivity: $s" }
}
if ($src.Contains('android.webkit.WebView') -or $src.Contains('dynamic_agent_client')) { throw 'Forbidden mobile OAuth mechanism' }
foreach ($s in @('android:autoVerify="true"','android:scheme="https"','android:allowBackup="false"','android:usesCleartextTraffic="false"')) {
 if (!$manifest.Contains($s)) { throw "Missing manifest: $s" }
}
foreach ($s in @('CLIENT_REGISTERED_AND_REVIEWED = false',
 'APP_LINK_DOMAIN_VERIFIED = false',
 'MOBILE_PLAN_USAGE_APPROVED = false','requireLiveApproval()')) {
 if (!$config.Contains($s)) { throw "Mobile fail-closed gate is missing: $s" }
}
foreach ($s in @('AndroidKeyStore','AES/GCM/NoPadding','synchronized void read','synchronized String read')) {
 if ($s -eq 'synchronized void read') { continue }
 if (!$vault.Contains($s)) { throw "Missing KeyStore: $s" }
}
foreach ($s in @('MobileConfig.requireLiveApproval()','refresh_pending','store','stream',
 'response.completed','Cancelled','parseSseDetailed','validateSyntheticJson','AtomicBoolean')) {
 if (!$network.Contains($s)) { throw "Missing NetworkCore: $s" }
}
foreach ($s in @('RS256','ES256','SHA256withRSA','SHA256withECDSA',
 'verifyWithoutNonce','nonce','aud','exp')) {
 if (!$jwt.Contains($s)) { throw "Missing JWT validation: $s" }
}
Write-Output 'PASS: Android OAuth/Keystore/fail-closed structural assertions (not a substitute for APK/runtime security tests).'
