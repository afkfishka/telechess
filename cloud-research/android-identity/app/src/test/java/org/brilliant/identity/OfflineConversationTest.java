package org.brilliant.identity;
import org.junit.Test;
import static org.junit.Assert.*;
import org.json.*;

public class OfflineConversationTest {
 @Test public void telegramExportImportAndManualAnnotation() throws Exception {
  String fixture="{\"name\":\"Fictional chat\",\"messages\":["
   +"{\"id\":11,\"from\":\"Alice\",\"text\":\"Hello\"},"
   +"{\"id\":12,\"from\":\"Bob\",\"text\":[\"Hi\",{\"type\":\"bold\",\"text\":\" there\"}]},"
   +"{\"id\":13,\"from\":\"Alice\",\"text\":\"\"}]}";
  OfflineConversation c=OfflineConversation.fromTelegramJson(fixture);
  assertEquals(2,c.messages.size());assertEquals("Alice",c.messages.get(0).author);
  assertEquals("Hi there",c.messages.get(1).text);assertEquals(11,c.targetId);
  OfflineConversation reviewed=new OfflineConversation(c.title,c.messages,12,"blunder","Manual explanation");
  OfflineConversation restored=OfflineConversation.fromJson(reviewed.toJson().toString());
  assertEquals(12,restored.targetId);assertEquals("blunder",restored.category);
  assertEquals("Manual explanation",restored.explanation);
  assertTrue(restored.toJson().getString("source").contains("user_selected"));
 }
 @Test public void rejectsMalformedAndOversizedExports() throws Exception {
  try{OfflineConversation.fromTelegramJson("{bad");fail();}catch(JSONException expected){}
  try{OfflineConversation.fromTelegramJson(new String(new char[10*1024*1024+1]));fail();}catch(IllegalArgumentException expected){}
  try{OfflineConversation.fromTelegramJson("{\"not_messages\":[]}");fail();}catch(JSONException expected){}
 }
}
