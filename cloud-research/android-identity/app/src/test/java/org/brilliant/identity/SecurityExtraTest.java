package org.brilliant.identity;

import org.junit.Test;
import static org.junit.Assert.*;
import org.json.*;
import java.io.StringReader;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.interfaces.ECPublicKey;
import java.security.interfaces.RSAPublicKey;
import java.security.spec.ECGenParameterSpec;
import java.util.Base64;
import java.util.concurrent.atomic.AtomicBoolean;

public class SecurityExtraTest {
  private static String b(byte[] data){
    return Base64.getUrlEncoder().withoutPadding().encodeToString(data);
  }
  private static void mustReject(Checked checked) {
    try {checked.run();fail("Expected rejected input");}
    catch(AssertionError assertion){throw assertion;}
    catch(Exception expected){}
  }
  interface Checked {void run() throws Exception;}

  @Test public void mobileClientNotConfiguredAndNeverSilentlyCallsCloud() {
    assertFalse(MobileConfig.loginConfigured());
    mustReject(() -> MobileConfig.requireLiveApproval());
    mustReject(() -> new NetworkCore().exchangeAndVerify("",
      "https://unconfigured.invalid/oauth/callback","code","verifier","nonce",true));
  }

  @Test public void minimalSyntheticAndStrictModelResponse() throws Exception {
    JSONObject body=NetworkCore.syntheticBody("synthetic-model");
    assertEquals("synthetic-model",body.getString("model"));
    assertFalse(body.getBoolean("store"));
    assertTrue(body.getBoolean("stream"));
    assertFalse(body.has("temperature"));
    assertFalse(body.has("max_output_tokens"));
    assertFalse(body.has("tools"));
    JSONObject window=new JSONObject(body.getJSONArray("input").getJSONObject(0).getString("content"));
    assertEquals(2,window.length());
    assertEquals(3,window.getInt("target_id"));
    assertEquals(3,window.getJSONArray("messages").length());
    String valid="{\"target_message_id\":3,\"author\":\"Аня\",\"category\":\"none\","
      +"\"evidence_ids\":[1,2],\"explanation\":\"Недостаточно данных.\"}";
    assertEquals("none",NetworkCore.validateSyntheticJson(valid).getString("category"));
    for(String invalid:new String[]{
      valid.replace("\"author\":\"Аня\"","\"author\":\"Борис\""),
      valid.replace("\"target_message_id\":3","\"target_message_id\":2"),
      valid.replace("\"category\":\"none\"","\"category\":\"superbrilliant\""),
      valid.replace("[1,2]","[3]"),
      valid.replace("[1,2]","[1,1]"),
      valid.replace("\"explanation\":\"Недостаточно данных.\"","\"explanation\":\"\""),
      valid.replace("\"none\",","\"none\",\"extra\":\"gold\",")
    })mustReject(() -> NetworkCore.validateSyntheticJson(invalid));
  }

  @Test public void sseCompletionErrorLimitAndCancelled() throws Exception {
    String delta="data: {\"type\":\"response.output_text.delta\",\"delta\":\"test\"}\n\n";
    String done="data: {\"type\":\"response.completed\",\"response\":"
      +"{\"status\":\"completed\",\"usage\":{\"input_tokens\":4,\"output_tokens\":2,\"total_tokens\":6}}}\n\n";
    NetworkCore.StreamResult success=NetworkCore.parseSseDetailed(new StringReader(delta+done),new AtomicBoolean());
    assertEquals("test",success.text);
    assertEquals(6,success.usage.getInt("total_tokens"));
    mustReject(() -> NetworkCore.parseSseDetailed(new StringReader(delta),new AtomicBoolean()));
    mustReject(() -> NetworkCore.parseSseDetailed(new StringReader(
      "data: {\"type\":\"response.failed\",\"response\":{}}\n\n"),new AtomicBoolean()));
    mustReject(() -> NetworkCore.parseSseDetailed(new StringReader(
      "data: {\"type\":\"response.completed\",\"response\":{\"status\":\"incomplete\"}}\n\n"),new AtomicBoolean()));
    String tooLong="data: "+new String(new char[128001]).replace('\0','x')+"\n\n";
    mustReject(() -> NetworkCore.parseSseDetailed(new StringReader(tooLong),new AtomicBoolean()));
    AtomicBoolean cancel=new AtomicBoolean(true);
    mustReject(() -> NetworkCore.parseSseDetailed(new StringReader(delta+done),cancel));
    StringBuilder heartbeats=new StringBuilder();
    for(int i=0;i<1300;i++)heartbeats.append(":heartbeat\n\n");
    mustReject(() -> NetworkCore.parseSseDetailed(new StringReader(heartbeats.toString()),new AtomicBoolean()));
  }

  @Test public void rsaForgeryWrongIssuerAudienceNonceExpiryAndUnknownKid() throws Exception {
    KeyPairGenerator gen=KeyPairGenerator.getInstance("RSA");
    gen.initialize(2048);
    KeyPair pair=gen.generateKeyPair();
    RSAPublicKey pk=(RSAPublicKey)pair.getPublic();
    JSONObject jwks=new JSONObject().put("keys",new JSONArray().put(new JSONObject()
      .put("kid","k1").put("kty","RSA")
      .put("n",b(pk.getModulus().toByteArray())).put("e",b(pk.getPublicExponent().toByteArray()))));
    String h=b("{\"alg\":\"RS256\",\"kid\":\"k1\"}".getBytes(StandardCharsets.UTF_8));
    String p=b(("{\"iss\":\"issuer\",\"aud\":\"client\",\"sub\":\"test-identity\","
      +"\"nonce\":\"nonce\",\"iat\":1000,\"exp\":2000}").getBytes(StandardCharsets.UTF_8));
    Signature sig=Signature.getInstance("SHA256withRSA");
    sig.initSign(pair.getPrivate());
    sig.update((h+"."+p).getBytes(StandardCharsets.US_ASCII));
    String original=h+"."+p+"."+b(sig.sign());
    assertEquals("test-identity",JwtVerifier.verify(original,jwks,"issuer","client","nonce",1100).getString("sub"));
    assertEquals("test-identity",JwtVerifier.verifyWithoutNonce(original,jwks,"issuer","client",1100).getString("sub"));
    mustReject(()->JwtVerifier.verify(original,jwks,"evil","client","nonce",1100));
    mustReject(()->JwtVerifier.verify(original,jwks,"issuer","evil","nonce",1100));
    mustReject(()->JwtVerifier.verify(original,jwks,"issuer","client","evil",1100));
    mustReject(()->JwtVerifier.verify(original,jwks,"issuer","client","nonce",2001));
    mustReject(()->JwtVerifier.verify(original.replace(h,
        b("{\"alg\":\"RS256\",\"kid\":\"unknown\"}".getBytes(StandardCharsets.UTF_8))),
        jwks,"issuer","client","nonce",1100));
    mustReject(()->JwtVerifier.verify(original.replace(h,b("{\"alg\":\"none\",\"kid\":\"k1\"}".getBytes(StandardCharsets.UTF_8))),
        jwks,"issuer","client","nonce",1100));
    mustReject(()->JwtVerifier.verify(original.replace(h,b("{\"alg\":\"HS256\",\"kid\":\"k1\"}".getBytes(StandardCharsets.UTF_8))),
        jwks,"issuer","client","nonce",1100));
    mustReject(()->JwtVerifier.verify(h+"."+p+"."+b(new byte[256]),jwks,"issuer","client","nonce",1100));
  }

  @Test public void es256SignatureAndTamper() throws Exception {
    KeyPairGenerator gen=KeyPairGenerator.getInstance("EC");
    gen.initialize(new ECGenParameterSpec("secp256r1"));
    KeyPair pair=gen.generateKeyPair();
    ECPublicKey pk=(ECPublicKey)pair.getPublic();
    byte[] x=unsigned32(pk.getW().getAffineX().toByteArray()),
           y=unsigned32(pk.getW().getAffineY().toByteArray());
    JSONObject jwks=new JSONObject().put("keys",new JSONArray().put(
      new JSONObject().put("kid","ec1").put("kty","EC").put("crv","P-256")
      .put("x",b(x)).put("y",b(y))));
    String h=b("{\"alg\":\"ES256\",\"kid\":\"ec1\"}".getBytes(StandardCharsets.UTF_8));
    String p=b(("{\"iss\":\"issuer\",\"aud\":\"client\",\"sub\":\"subject\","
      +"\"nonce\":\"N\",\"iat\":1000,\"exp\":2000}").getBytes(StandardCharsets.UTF_8));
    // Java 17 local unit tests can emit IEEE P1363 (JWS) format directly.
    Signature signer=Signature.getInstance("SHA256withECDSAinP1363Format");
    signer.initSign(pair.getPrivate());
    signer.update((h+"."+p).getBytes(StandardCharsets.US_ASCII));
    String token=h+"."+p+"."+b(signer.sign());
    assertEquals("subject",JwtVerifier.verify(token,jwks,"issuer","client","N",1100).getString("sub"));
    mustReject(()->JwtVerifier.verify(token,jwks,"issuer","client","wrong",1100));
    mustReject(()->JwtVerifier.verify(token.substring(0,token.length()-3)+"abc",jwks,"issuer","client","N",1100));
  }
  private static byte[] unsigned32(byte[] src) {
    byte[] result=new byte[32];
    int start=Math.max(0,src.length-32), size=Math.min(src.length,32);
    System.arraycopy(src,start,result,32-size,size);
    return result;
  }
}
