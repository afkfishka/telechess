package org.brilliant.identity;
import android.content.Context;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import java.security.KeyStore;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import android.util.Base64;
import java.nio.charset.StandardCharsets;

final class Vault {
    private static final String ALIAS="brilliant.identity.v1";
    private final Context context;
    Vault(Context context) { this.context=context.getApplicationContext(); }
    synchronized void save(String value) throws Exception {
        KeyStore ks=KeyStore.getInstance("AndroidKeyStore"); ks.load(null);
        if(!ks.containsAlias(ALIAS)) {
            KeyGenerator gen=KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES,"AndroidKeyStore");
            gen.init(new KeyGenParameterSpec.Builder(ALIAS,KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());
            gen.generateKey();
        }
        Cipher c=Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.ENCRYPT_MODE,(SecretKey)ks.getKey(ALIAS,null));
        String record=Base64.encodeToString(c.getIV(),Base64.NO_WRAP)+":"+Base64.encodeToString(c.doFinal(value.getBytes(StandardCharsets.UTF_8)),Base64.NO_WRAP);
        if(!context.getSharedPreferences("identity",Context.MODE_PRIVATE).edit().putString("record",record).commit())
            throw new java.io.IOException("Credential persistence failed");
    }
    synchronized String read() throws Exception {
        String record=context.getSharedPreferences("identity",Context.MODE_PRIVATE).getString("record",null);
        if(record==null)return null;
        String[] parts=record.split(":",-1);
        if(parts.length!=2)throw new SecurityException("Invalid vault record");
        KeyStore ks=KeyStore.getInstance("AndroidKeyStore");ks.load(null);
        Cipher c=Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.DECRYPT_MODE,(SecretKey)ks.getKey(ALIAS,null),
            new javax.crypto.spec.GCMParameterSpec(128,Base64.decode(parts[0],Base64.NO_WRAP)));
        return new String(c.doFinal(Base64.decode(parts[1],Base64.NO_WRAP)),StandardCharsets.UTF_8);
    }
    synchronized void clear() throws Exception {
        if(!context.getSharedPreferences("identity",Context.MODE_PRIVATE).edit().remove("record").commit())
            throw new java.io.IOException("Cannot clear vault");
        KeyStore ks=KeyStore.getInstance("AndroidKeyStore");ks.load(null);ks.deleteEntry(ALIAS);
    }
    // Rotation invalidates the previous record; failure requires signing in again.
    synchronized void rotate() throws Exception {
        String value=read();if(value==null)return;clear();save(value);
    }
}
