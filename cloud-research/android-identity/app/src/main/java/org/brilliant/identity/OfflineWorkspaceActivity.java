package org.brilliant.identity;

import android.app.*;
import android.os.Bundle;
import android.content.*;
import android.net.Uri;
import android.widget.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

public final class OfflineWorkspaceActivity extends Activity {
 private static final int PICK_TELEGRAM=41, EXPORT=42;
 private EditText title, dialogue, explanation;
 private Spinner target, category;
 private TextView status;
 private OfflineConversation current;
 private final String[] categories={"brilliant","great","best","excellent","good","book","inaccuracy","mistake","miss","blunder","none"};
 private final String[] labels={"Блестящий ход","Сильный ход","Лучший ход","Отличный ход","Хороший ход","Теория","Неточность","Ошибка","Серьёзная ошибка","Грубая ошибка","Без оценки"};
 @Override public void onCreate(Bundle b){
  super.onCreate(b);
  ScrollView scroll=new ScrollView(this); LinearLayout root=new LinearLayout(this);root.setOrientation(1);
  int pad=(int)(16*getResources().getDisplayMetrics().density);root.setPadding(pad,pad,pad,pad);scroll.addView(root);
  TextView h=new TextView(this);h.setText("БРИИИЛИАНТ · Локальная переписка");h.setTextSize(22);root.addView(h);
  TextView note=new TextView(this);note.setText("Полностью офлайн. Оценки назначаются вручную. Автоматический ИИ-анализ здесь не выполняется.");root.addView(note);
  title=new EditText(this);title.setHint("Название диалога");root.addView(title);
  dialogue=new EditText(this);dialogue.setHint("Один месседж на строку: Автор: текст сообщения");dialogue.setMinLines(8);dialogue.setGravity( android.view.Gravity.TOP);root.addView(dialogue);
  Button refresh=new Button(this);refresh.setText("Обновить список сообщений для оценки");refresh.setOnClickListener(v->refreshTargets());root.addView(refresh);
  Button importButton=new Button(this);importButton.setText("Импортировать Telegram JSON…");importButton.setOnClickListener(v->pickTelegram());root.addView(importButton);
  target=new Spinner(this);root.addView(new TextView(this){{setText("Оцениваемое сообщение");}});root.addView(target);
  category=new Spinner(this);category.setAdapter(new ArrayAdapter<>(this,android.R.layout.simple_spinner_dropdown_item,labels));root.addView(new TextView(this){{setText("Категория шахматной оценки");}});root.addView(category);
  explanation=new EditText(this);explanation.setHint("Объяснение оценки (вручную)");explanation.setMinLines(3);explanation.setGravity(android.view.Gravity.TOP);root.addView(explanation);
  Button save=new Button(this);save.setText("Сохранить локально");save.setOnClickListener(v->saveLocal());root.addView(save);
  Button load=new Button(this);load.setText("Загрузить сохранённое");load.setOnClickListener(v->loadLocal());root.addView(load);
  Button export=new Button(this);export.setText("Экспортировать JSON…");export.setOnClickListener(v->export());root.addView(export);
  status=new TextView(this);status.setPadding(0,pad,0,pad);root.addView(status);
  setContentView(scroll);refreshTargets();
 }
 private void refreshTargets(){
  String[] lines=dialogue.getText().toString().split("\\R");
  ArrayList<String> items=new ArrayList<>();
  for(int i=0;i<lines.length;i++)if(!lines[i].trim().isEmpty())items.add((i+1)+". "+lines[i].trim());
  target.setAdapter(new ArrayAdapter<>(this,android.R.layout.simple_spinner_dropdown_item,items));
 }
 private void pickTelegram(){
  Intent i=new Intent(Intent.ACTION_OPEN_DOCUMENT);i.setType("application/json");i.addCategory(Intent.CATEGORY_OPENABLE);
  startActivityForResult(i,PICK_TELEGRAM);
 }
 @Override protected void onActivityResult(int request,int result,Intent data){
  super.onActivityResult(request,result,data);if(result!=RESULT_OK||data==null||data.getData()==null)return;
  try{
   if(request==PICK_TELEGRAM){
    String raw=readDocument(data.getData());current=OfflineConversation.fromTelegramJson(raw);
    title.setText(current.title);dialogue.setText(current.asLines());refreshTargets();
    status.setText("Импортировано локально: "+current.messages.size()+" сообщений. Ничего не отправлялось.");
   }else if(request==EXPORT){
    String raw=buildCurrent().toJson().toString(2);
    try(OutputStream out=getContentResolver().openOutputStream(data.getData())){if(out==null)throw new IOException("Не удалось открыть файл");out.write(raw.getBytes(StandardCharsets.UTF_8));}
    status.setText("Экспорт завершён. Файл сохранён выбранным вами способом.");
   }
  }catch(Exception e){status.setText("Ошибка обработки файла: "+e.getMessage());}
 }
 private String readDocument(Uri uri)throws Exception{
  try(InputStream in=getContentResolver().openInputStream(uri);ByteArrayOutputStream out=new ByteArrayOutputStream()){
   if(in==null)throw new IOException("Файл недоступен");byte[] b=new byte[8192];int n;
   while((n=in.read(b))!=-1){if(out.size()+n>10*1024*1024)throw new IOException("Файл больше 10 МБ");out.write(b,0,n);}
   return new String(out.toByteArray(),StandardCharsets.UTF_8);
  }
 }
 private OfflineConversation buildCurrent(){
  ArrayList<OfflineConversation.Message> msgs=new ArrayList<>();String[] lines=dialogue.getText().toString().split("\\R");
  for(int i=0;i<lines.length;i++){String line=lines[i].trim();if(line.isEmpty())continue;int colon=line.indexOf(':');String who=colon>0?line.substring(0,colon).trim():"Участник";String text=colon>0?line.substring(colon+1).trim():line;msgs.add(new OfflineConversation.Message(i+1,who,text));}
  int pos=target.getSelectedItemPosition();int targetLine=pos>=0&&pos<msgs.size()?msgs.get(pos).id:(msgs.isEmpty()?-1:msgs.get(0).id);
  String cat=categories[Math.max(0,category.getSelectedItemPosition())];
  return new OfflineConversation(title.getText().toString().trim(),msgs,targetLine,cat,explanation.getText().toString().trim());
 }
 private void saveLocal(){
  try{current=buildCurrent();if(current.messages.isEmpty())throw new IllegalArgumentException("Добавьте сообщения");
   try(FileOutputStream out=openFileOutput("offline-conversation.json",MODE_PRIVATE)){out.write(current.toJson().toString(2).getBytes(StandardCharsets.UTF_8));}
   status.setText("Сохранено в закрытом хранилище приложения. Сеть не использовалась.");
  }catch(Exception e){status.setText("Не удалось сохранить: "+e.getMessage());}
 }
 private void loadLocal(){
  try(InputStream in=openFileInput("offline-conversation.json");ByteArrayOutputStream out=new ByteArrayOutputStream()){
   byte[] b=new byte[4096];int n;while((n=in.read(b))!=-1)out.write(b,0,n);
   current=OfflineConversation.fromJson(new String(out.toByteArray(),StandardCharsets.UTF_8));
   title.setText(current.title);dialogue.setText(current.asLines());explanation.setText(current.explanation);
   for(int i=0;i<categories.length;i++)if(categories[i].equals(current.category))category.setSelection(i);
   refreshTargets();status.setText("Локальная переписка загружена.");
  }catch(Exception e){status.setText("Нет сохранённого диалога или файл повреждён.");}
 }
 private void export(){
  try{buildCurrent();Intent i=new Intent(Intent.ACTION_CREATE_DOCUMENT);i.addCategory(Intent.CATEGORY_OPENABLE);i.setType("application/json");i.putExtra(Intent.EXTRA_TITLE,"brilliant-offline-review.json");startActivityForResult(i,EXPORT);}
  catch(Exception e){status.setText("Не удалось подготовить экспорт.");}
 }
}
