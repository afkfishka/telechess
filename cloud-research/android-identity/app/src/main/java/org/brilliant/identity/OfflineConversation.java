package org.brilliant.identity;
import org.json.*;
import java.util.*;

final class OfflineConversation {
 static final class Message {final int id;final String author,text;Message(int id,String author,String text){this.id=id;this.author=author;this.text=text;}}
 final String title,category,explanation;final List<Message> messages;final int targetId;
 OfflineConversation(String title,List<Message> messages,int targetId,String category,String explanation){
  this.title=title==null||title.isEmpty()?"Без названия":title;this.messages=Collections.unmodifiableList(new ArrayList<>(messages));this.targetId=targetId;this.category=category;this.explanation=explanation;
 }
 String asLines(){StringBuilder b=new StringBuilder();for(Message m:messages){if(b.length()>0)b.append('\n');b.append(m.author).append(": ").append(m.text);}return b.toString();}
 JSONObject toJson() throws Exception {JSONArray a=new JSONArray();for(Message m:messages)a.put(new JSONObject().put("id",m.id).put("author",m.author).put("text",m.text));return new JSONObject().put("title",title).put("messages",a).put("target_id",targetId).put("category",category).put("explanation",explanation).put("source","manual_or_user_selected_telegram_export");}
 static OfflineConversation fromJson(String raw)throws Exception{
  JSONObject o=new JSONObject(raw);JSONArray a=o.getJSONArray("messages");if(a.length()>10000)throw new IllegalArgumentException("Слишком много сообщений");
  ArrayList<Message> m=new ArrayList<>();for(int i=0;i<a.length();i++){JSONObject x=a.getJSONObject(i);m.add(new Message(x.getInt("id"),x.getString("author"),x.getString("text")));}
  return new OfflineConversation(o.optString("title",""),m,o.optInt("target_id",-1),o.optString("category","none"),o.optString("explanation",""));
 }
 static OfflineConversation fromTelegramJson(String raw)throws Exception{
  if(raw==null||raw.length()>10*1024*1024)throw new IllegalArgumentException("Экспорт больше 10 МБ");
  JSONObject root=new JSONObject(raw);JSONArray a=root.getJSONArray("messages");if(a.length()>10000)throw new IllegalArgumentException("Больше 10 000 сообщений");
  ArrayList<Message> messages=new ArrayList<>();
  for(int i=0;i<a.length();i++){
   JSONObject x=a.getJSONObject(i);Object value=x.opt("text");String text=flatten(value);
   if(text.trim().isEmpty())continue;
   String author=x.optString("from","Участник");int id=x.optInt("id",i+1);
   messages.add(new Message(id,author,text));
  }
  return new OfflineConversation(root.optString("name","Telegram export"),messages,messages.isEmpty()?-1:messages.get(0).id,"none","");
 }
 private static String flatten(Object v)throws Exception{
  if(v instanceof String)return(String)v;
  if(v instanceof JSONArray){StringBuilder b=new StringBuilder();JSONArray a=(JSONArray)v;for(int i=0;i<a.length();i++){Object x=a.get(i);if(x instanceof JSONObject)b.append(((JSONObject)x).optString("text",""));else if(x instanceof String)b.append(x);}return b.toString();}
  return "";
 }
}
