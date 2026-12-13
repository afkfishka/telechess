package org.brilliant.identity;
import org.junit.Test;
import static org.junit.Assert.*;
import org.json.*;
import java.io.StringReader;
import java.security.*;
import java.security.interfaces.RSAPublicKey;
import java.util.Base64;
import java.nio.charset.StandardCharsets;

public class CoreTest {
 static String b(byte[] a){return Base64.getUrlEncoder().withoutPadding().encodeToString(a);}
 @Test public void rsaAndTamper() throws Exception {
  KeyPairGenerator g=KeyPairGenerator.getInstance("RSA");g.initialize(2048);KeyPair k=g.generateKeyPair();
  RSAPublicKey pub=(RSAPublicKey)k.getPublic();
  JSONObject jwks=new JSONObject().put("keys",new JSONArray().put(new JSONObject().put("kid","fixture").put("kty","RSA").put("n",b(pub.getModulus().toByteArray())).put("e",b(pub.getPublicExponent().toByteArray()))));
  String h=b("{\"alg\":\"RS256\",\"kid\":\"fixture\"}".getBytes(StandardCharsets.UTF_8));
  String payload=b("{\"iss\":\"fixture-issuer\",\"sub\":\"fixture-sub\",\"aud\":\"fixture-client\",\"nonce\":\"fixture-nonce\",\"iat\":1000,\"exp\":2000}".getBytes(StandardCharsets.UTF_8));
  Signature s=Signature.getInstance("SHA256withRSA");s.initSign(k.getPrivate());s.update((h+"."+payload).getBytes(StandardCharsets.US_ASCII));String token=h+"."+payload+"."+b(s.sign());
  assertEquals("fixture-sub",JwtVerifier.verify(token,jwks,"fixture-issuer","fixture-client","fixture-nonce",1100).getString("sub"));
  try{JwtVerifier.verify(token,jwks,"fixture-issuer","fixture-client","wrong",1100);fail();}catch(SecurityException expected){}
  byte[] wrong=new byte[256];try{JwtVerifier.verify(h+"."+payload+"."+b(wrong),jwks,"fixture-issuer","fixture-client","fixture-nonce",1100);fail();}catch(SecurityException expected){}
 }
 @Test public void sseAndCatalog() throws Exception {
  String delta="data: {\"type\":\"response.output_text.delta\",\"delta\":\"hello\"}\n\n";
  String done="data: {\"type\":\"response.completed\",\"response\":{\"status\":\"completed\"}}\n\n";
  assertEquals("hello",NetworkCore.parseSse(new StringReader(delta+done)));
  try{NetworkCore.parseSse(new StringReader(delta));fail();}catch(java.io.IOException expected){}
  JSONObject catalog=new JSONObject("{\"models\":[{\"slug\":\"visible\",\"display_name\":\"Visible\",\"visibility\":\"list\"},{\"slug\":\"hidden\",\"visibility\":\"hidden\"}]}");
  assertEquals(1,NetworkCore.parseModels(catalog).size());
  JSONObject body=NetworkCore.syntheticBody("visible");assertFalse(body.getBoolean("store"));assertTrue(body.getBoolean("stream"));
 }
 @Test public void liveGate() throws Exception {
  try{new NetworkCore().exchangeAndVerify("fixture","https://fixture.invalid/callback","code","verifier","nonce",true);fail();}catch(SecurityException expected){}
 }
}
