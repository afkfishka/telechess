package org.brilliant.identity;
import org.json.*;
import java.util.Base64;
import java.math.BigInteger;
import java.security.*;
import java.security.spec.*;
import java.nio.charset.StandardCharsets;

final class JwtVerifier {
 static byte[] decode(String s) { return Base64.getUrlDecoder().decode(s); }
 static BigInteger number(String s) { return new BigInteger(1,decode(s)); }
 static JSONObject json(String s) throws Exception { return new JSONObject(new String(decode(s),StandardCharsets.UTF_8)); }
 static void require(boolean ok) { if(!ok) throw new SecurityException("Invalid identity token"); }
 static JSONObject verify(String jwt, JSONObject jwks, String issuer, String client, String nonce, long now) throws Exception {
  return verifyInternal(jwt,jwks,issuer,client,nonce,now,true);
 }
 static JSONObject verifyWithoutNonce(String jwt, JSONObject jwks, String issuer, String client, long now) throws Exception {
  return verifyInternal(jwt,jwks,issuer,client,null,now,false);
 }
 private static JSONObject verifyInternal(String jwt, JSONObject jwks, String issuer,
           String client, String nonce, long now, boolean requireNonce) throws Exception {
  require(jwt.length()<=65536);
  String[] p=jwt.split("\\.",-1); require(p.length==3);
  JSONObject h=json(p[0]); String alg=h.getString("alg"), kid=h.getString("kid");
  require(("RS256".equals(alg)||"ES256".equals(alg)) && !kid.isEmpty() && !h.has("crit"));
  JSONArray keys=jwks.getJSONArray("keys"); JSONObject key=null;
  for(int i=0;i<keys.length();i++) {
   JSONObject k=keys.getJSONObject(i);
   if(kid.equals(k.optString("kid"))) { require(key==null); key=k; }
  }
  require(key!=null && (!key.has("alg")||alg.equals(key.getString("alg"))) && (!key.has("use")||"sig".equals(key.getString("use"))));
  if(key.has("key_ops")) { JSONArray ops=key.getJSONArray("key_ops"); boolean allowed=false; for(int i=0;i<ops.length();i++) allowed|="verify".equals(ops.getString(i)); require(allowed); }
  PublicKey pk; Signature sig; byte[] signature=decode(p[2]);
  if("RS256".equals(alg)) {
   require("RSA".equals(key.getString("kty")));
   BigInteger n=number(key.getString("n")), e=number(key.getString("e")); require(n.bitLength()>=2048 && n.bitLength()<=8192);
   pk=KeyFactory.getInstance("RSA").generatePublic(new RSAPublicKeySpec(n,e)); sig=Signature.getInstance("SHA256withRSA");
  } else {
   require("EC".equals(key.getString("kty")) && "P-256".equals(key.getString("crv")) && signature.length==64);
   byte[] x=decode(key.getString("x")), y=decode(key.getString("y")); require(x.length==32 && y.length==32);
   AlgorithmParameters ap=AlgorithmParameters.getInstance("EC"); ap.init(new ECGenParameterSpec("secp256r1"));
   pk=KeyFactory.getInstance("EC").generatePublic(new ECPublicKeySpec(new ECPoint(new BigInteger(1,x),new BigInteger(1,y)),ap.getParameterSpec(ECParameterSpec.class)));
   sig=Signature.getInstance("SHA256withECDSA"); signature=der(signature);
  }
  sig.initVerify(pk); sig.update((p[0]+"."+p[1]).getBytes(StandardCharsets.US_ASCII)); require(sig.verify(signature));
  JSONObject c=json(p[1]); require(issuer.equals(c.getString("iss")) && !c.getString("sub").isEmpty());
  Object aud=c.get("aud"); boolean match=false; int count=1;
  if(aud instanceof String) match=client.equals(aud);
  else if(aud instanceof JSONArray) { JSONArray a=(JSONArray)aud; count=a.length(); for(int i=0;i<count;i++) match|=client.equals(a.getString(i)); }
  require(match && (count==1 || client.equals(c.optString("azp"))) && (!c.has("azp")||client.equals(c.getString("azp"))));
  require(c.getLong("exp")>now && c.getLong("iat")<=now+60 && (!c.has("nbf")||c.getLong("nbf")<=now+60));
  if(requireNonce)require(nonce!=null && nonce.equals(c.getString("nonce")));
  return c;
 }
 static byte[] der(byte[] raw) {
  byte[] r=new BigInteger(1,java.util.Arrays.copyOfRange(raw,0,32)).toByteArray(), s=new BigInteger(1,java.util.Arrays.copyOfRange(raw,32,64)).toByteArray();
  byte[] out=new byte[6+r.length+s.length]; out[0]=48; out[1]=(byte)(out.length-2); out[2]=2; out[3]=(byte)r.length;
  System.arraycopy(r,0,out,4,r.length); out[4+r.length]=2; out[5+r.length]=(byte)s.length; System.arraycopy(s,0,out,6+r.length,s.length); return out;
 }
}
