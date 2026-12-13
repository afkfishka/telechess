package org.brilliant.identity;

import android.app.Activity;
import android.app.AlertDialog;
import android.os.Bundle;
import android.net.Uri;
import android.content.Intent;
import android.widget.*;
import androidx.browser.customtabs.CustomTabsIntent;
import java.security.SecureRandom;
import java.security.MessageDigest;
import android.util.Base64;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Map;
import java.util.concurrent.atomic.AtomicBoolean;

public final class MainActivity extends Activity {
    // Configure only after public client registration and App Link verification.
    private static final String CLIENT = MobileConfig.CLIENT_ID;
    private static final String CALLBACK = MobileConfig.CALLBACK_URL;
    private static final String PLAN = "offline_access resource.invoke chatgpt.tokens.use.direct";
    private static final boolean PLAN_APPROVED_FOR_MOBILE = MobileConfig.MOBILE_PLAN_USAGE_APPROVED;
    private static final SecureRandom RANDOM = new SecureRandom();
    private TextView status;
    private TextView output;
    private Switch plan;
    private CheckBox creditsOff;
    private Spinner models;
    private Button cancelButton;
    private ArrayAdapter<String> modelAdapter;
    private final ArrayList<String> modelSlugs=new ArrayList<>();
    private final AtomicBoolean cancelled=new AtomicBoolean(false);
    private volatile Thread activeRequest;
    private Vault vault;
    private final NetworkCore core=new NetworkCore();
    private String state, nonce, verifier;
    private boolean requestedPlan;
    private long started;
    // The audited mobile public-client configuration is intentionally absent.
    // When it is provisioned, use the same fail-closed NetworkCore validator.
    private final VerifiedOidc oidc = MobileConfig.loginConfigured()?new NetworkCore():null;

    @Override public void onCreate(Bundle b) {
        super.onCreate(b);
        vault=new Vault(this);
        ScrollView scroll=new ScrollView(this);
        LinearLayout l = new LinearLayout(this);
        l.setOrientation(LinearLayout.VERTICAL);
        int pad=(int)(18*getResources().getDisplayMetrics().density);
        l.setPadding(pad,pad,pad,pad);
        scroll.addView(l);
        TextView heading=new TextView(this);
        heading.setText("БРИИИЛИАНТ · Мой ChatGPT");
        heading.setTextSize(22);
        l.addView(heading);
        Button offline=new Button(this);
        offline.setText("Открыть офлайн-анализ переписок");
        offline.setOnClickListener(v -> startActivity(new Intent(this,OfflineWorkspaceActivity.class)));
        l.addView(offline);
        status = new TextView(this);
        status.setText(MobileConfig.loginConfigured()
          ?"OAuth client configured. Sign-in requires your explicit consent."
          :"Вход отключён: нет подтверждённого mobile OAuth client и HTTPS App Link.");
        status.setTextSize(15);
        status.setPadding(0,pad/2,0,pad/2);
        l.addView(status);
        plan = new Switch(this);
        plan.setText("Разрешаю запрос доступа к лимитам ChatGPT Plus");
        plan.setEnabled(MobileConfig.loginConfigured()&&PLAN_APPROVED_FOR_MOBILE);
        plan.setChecked(false);
        l.addView(plan);
        Button login = new Button(this); login.setText("Войти через ChatGPT (браузер)");
        login.setOnClickListener(v -> begin()); l.addView(login);
        Button available=new Button(this);
        available.setText("Доступные модели этого аккаунта");
        available.setOnClickListener(v -> loadModels());
        l.addView(available);
        models=new Spinner(this);
        modelAdapter=new ArrayAdapter<>(this,android.R.layout.simple_spinner_item,new ArrayList<String>());
        modelAdapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        models.setAdapter(modelAdapter);
        l.addView(models);
        creditsOff=new CheckBox(this);
        creditsOff.setText("Проверил: дополнительные платные credits для приложений в ChatGPT → Usage выключены");
        creditsOff.setChecked(false);
        l.addView(creditsOff);
        Button sample=new Button(this);
        sample.setText("Проанализировать 1 ВЫМЫШЛЕННЫЙ диалог");
        sample.setOnClickListener(v -> confirmSynthetic());
        l.addView(sample);
        cancelButton=new Button(this);
        cancelButton.setText("Отменить облачный запрос");
        cancelButton.setEnabled(false);
        cancelButton.setOnClickListener(v -> cancelSynthetic());
        l.addView(cancelButton);
        Button preview=new Button(this);
        preview.setText("Показать тестовый диалог (без интернета)");
        preview.setOnClickListener(v -> previewSynthetic());
        l.addView(preview);
        Button local=new Button(this);
        local.setText("Локальная статистика (не остаток Plus)");
        local.setOnClickListener(v -> showLocalStats());
        l.addView(local);
        Button logout=new Button(this);
        logout.setText("Выйти из аккаунта на телефоне");
        logout.setOnClickListener(v -> confirmLogout());
        l.addView(logout);
        output=new TextView(this);
        output.setText("Никаких запросов к OpenAI без отдельного подтверждения.\n"
            +"Облачная модель не работает без интернета; локальная Gemma исследуется отдельно.");
        output.setTextIsSelectable(true);
        output.setPadding(0,pad,0,pad);
        l.addView(output);
        setContentView(scroll);
        callback(getIntent());
    }
    @Override protected void onNewIntent(Intent i) { super.onNewIntent(i); setIntent(i); callback(i); }
    @Override protected void onDestroy() { cancelled.set(true); super.onDestroy(); }
    static String random() { byte[] b=new byte[32]; RANDOM.nextBytes(b); return b64(b); }
    static String b64(byte[] b) { return Base64.encodeToString(b, Base64.URL_SAFE | Base64.NO_PADDING | Base64.NO_WRAP); }
    private void begin() {
        if (!MobileConfig.loginConfigured() || oidc == null || !plan.isChecked()) {
            status.setText("Blocked: public client, verified HTTPS App Link and reviewed OIDC SDK required.");
            return;
        }
        try {
            state=random(); nonce=random(); verifier=random(); started=android.os.SystemClock.elapsedRealtime();
            requestedPlan=PLAN_APPROVED_FOR_MOBILE && plan.isChecked();
            String challenge=b64(MessageDigest.getInstance("SHA-256").digest(verifier.getBytes(StandardCharsets.US_ASCII)));
            Uri.Builder u=Uri.parse("https://auth.openai.com/api/accounts/authorize").buildUpon()
                .appendQueryParameter("client_id", CLIENT).appendQueryParameter("redirect_uri", CALLBACK)
                .appendQueryParameter("response_type","code").appendQueryParameter("state",state)
                .appendQueryParameter("nonce",nonce).appendQueryParameter("code_challenge",challenge)
                .appendQueryParameter("code_challenge_method","S256")
                .appendQueryParameter("scope","openid profile email"+(requestedPlan?" "+PLAN:""));
            if(requestedPlan) u.appendQueryParameter("resource","https://api.openai.com/v1");
            new CustomTabsIntent.Builder().build().launchUrl(this,u.build());
        } catch(Exception e) { clearAttempt(); status.setText("Unable to start browser authorization."); }
    }
    private void clearAttempt() { state=null; nonce=null; verifier=null; started=0; }
    private void callback(Intent i) {
        Uri u=i.getData(); if(u==null) return;
        Uri expected=Uri.parse(CALLBACK);
        if(!MobileConfig.loginConfigured() || !"https".equals(u.getScheme())
           || !expected.getEncodedAuthority().equals(u.getEncodedAuthority())
           || !expected.getEncodedPath().equals(u.getEncodedPath()) || u.getFragment()!=null) return;
        if(state==null || android.os.SystemClock.elapsedRealtime()-started>600000
           || u.getQueryParameters("state").size()!=1
           || !state.equals(u.getQueryParameter("state"))) { clearAttempt(); status.setText("Rejected callback: missing or invalid attempt."); return; }
        String v=verifier, n=nonce; boolean allowPlan=requestedPlan; clearAttempt();
        if(u.getQueryParameter("error")!=null || u.getQueryParameters("code").size()!=1 || oidc==null) {
            status.setText("Authorization cancelled or unavailable."); return;
        }
        String code=u.getQueryParameter("code");
        if(code==null || code.isEmpty()) return;
        new Thread(() -> {
            try {
                VerifiedOidc.Session s=oidc.exchangeAndVerify(CLIENT,CALLBACK,code,v,n,allowPlan);
                // SDK contract includes signature, issuer, audience, expiry and nonce checks.
                if(s==null || s.subject==null || s.subject.isEmpty()) throw new SecurityException();
                new Vault(this).save(s.serialized);
                runOnUiThread(() -> status.setText("Verified identity stored."));
            } catch(Exception e) { runOnUiThread(() -> status.setText("Token exchange or verification failed.")); }
        }).start();
    }

    private boolean mayUseCloud(String operation) {
        if(!MobileConfig.loginConfigured()) {
            status.setText(operation+": недоступно — отсутствует одобренный OAuth-клиент, "
                +"подтверждённый App Link или mobile plan permission.");
            return false;
        }
        return true;
    }

    private void runBackground(String label, Work work) {
        if(activeRequest!=null && activeRequest.isAlive()) {
            status.setText("Другая операция ещё выполняется; повторный запуск отклонён.");
            return;
        }
        status.setText(label+"…");
        Thread job=new Thread(() -> {
            try { work.execute(); }
            catch(Exception e) {
                String safe=e instanceof SecurityException ? "Доступ заблокирован: "+e.getMessage()
                    :"Операция завершилась ошибкой; проверь сеть, разрешения или повтори вход.";
                runOnUiThread(() -> status.setText(safe));
            } finally {activeRequest=null;}
        },"brilliant-"+label);
        activeRequest=job;
        job.start();
    }
    private interface Work {void execute() throws Exception;}

    private void loadModels() {
        if(!mayUseCloud("Каталог моделей"))return;
        runBackground("Получение разрешённых моделей", () -> {
            Map<String,String> received=core.models(vault);
            ArrayList<String> allowed=new ArrayList<>(received.keySet());
            runOnUiThread(() -> {
                modelSlugs.clear();
                modelSlugs.addAll(allowed);
                modelAdapter.clear();
                for(String slug:allowed)modelAdapter.add(slug);
                modelAdapter.notifyDataSetChanged();
                status.setText("Каталог OpenAI: "+allowed.size()+" моделей. "
                    +"Это не проверка остатка Plus.");
            });
        });
    }

    private void previewSynthetic() {
        try {
            String fixture=NetworkCore.syntheticBody("local-preview")
                .getJSONArray("input").getJSONObject(0).getString("content");
            output.setText("Локальная вымышленная переписка, без HTTP:\n"+fixture);
            status.setText("Предпросмотр создан на телефоне. Квота не расходуется.");
        }catch(Exception e){status.setText("Ошибка создания вымышленного эпизода.");}
    }

    private void showLocalStats() {
        output.setText(LocalUsage.summary(this));
    }

    private void confirmSynthetic() {
        if(!mayUseCloud("Синтетический анализ"))return;
        if(!plan.isChecked()) {
            status.setText("Сначала отдельно разреши использование ChatGPT plan usage.");
            return;
        }
        if(!creditsOff.isChecked()) {
            status.setText("Сначала проверь выключение дополнительных credits в ChatGPT → Usage.");
            return;
        }
        if(modelSlugs.isEmpty() || models.getSelectedItem()==null) {
            status.setText("Сначала получи настоящий каталог моделей этого аккаунта.");
            return;
        }
        if(activeRequest!=null && activeRequest.isAlive()) {
            status.setText("Запрос уже выполняется. Дублированная отправка запрещена.");
            return;
        }
        String slug=models.getSelectedItem().toString();
        if(!modelSlugs.contains(slug)) {
            status.setText("Выбранная модель не подтверждена каталогом.");
            return;
        }
        new AlertDialog.Builder(this).setTitle("Одна облачная операция")
            .setMessage("Отправить один ВЫМЫШЛЕННЫЙ разговор в OpenAI и использовать "
              +"разрешённую квоту Plus? Запрос требует интернета. При включённых дополнительных "
              +"credits возможен платный расход. Даже отменённый запрос может списать лимит.")
            .setNegativeButton("Отмена", (dialog,which)->{})
            .setPositiveButton("Отправить 1 запрос", (dialog,which)->submitSynthetic(slug))
            .show();
    }

    private void submitSynthetic(String slug) {
        if(!MobileConfig.loginConfigured() || !modelSlugs.contains(slug)
            || !plan.isChecked() || !creditsOff.isChecked()) {
            status.setText("Запрос отклонён: повторно проверь разрешения.");
            return;
        }
        plan.setChecked(false);
        creditsOff.setChecked(false);
        cancelled.set(false);
        cancelButton.setEnabled(true);
        runBackground("Один вымышленный облачный запрос", () -> {
            boolean started=false, completed=false;
            try {
                LocalUsage.begin(this);
                started=true;
                NetworkCore.StreamResult result=core.synthetic(vault,slug,true,cancelled);
                completed=true;
                LocalUsage.finish(this,"completed",result.usage);
                String raw=result.text;
                String verdict;
                try {
                    verdict=NetworkCore.validateSyntheticJson(raw).toString(2);
                } catch(Exception invalid) {
                    verdict="API completed, но JSON-ответ не прошёл проверку "
                        +"5-польной схемы и автора. Запрос мог потратить квоту.";
                }
                String report=verdict+"\n\n"+LocalUsage.summary(this);
                runOnUiThread(() -> {
                    cancelButton.setEnabled(false);
                    status.setText("Синтетическая операция завершена; правильность оценки не гарантируется.");
                    output.setText(report);
                });
            } catch(Exception e) {
                if(started && !completed) {
                    try{LocalUsage.finish(this,cancelled.get()?"cancelled":"failed",null);}
                    catch(Exception ignored){}
                }
                throw e;
            } finally {runOnUiThread(() -> cancelButton.setEnabled(false));}
        });
    }

    private void cancelSynthetic() {
        cancelled.set(true);
        cancelButton.setEnabled(false);
        status.setText("Отмена отправлена. Если запрос уже дошёл до OpenAI, "
            +"квота могла быть израсходована.");
    }

    private void confirmLogout() {
        new AlertDialog.Builder(this).setTitle("Отключить аккаунт на A55?")
            .setMessage("Зашифрованные токены Android KeyStore будут удалены с телефона. "
                +"Это не гарантирует удаление разрешений на сервере OpenAI; "
                +"при необходимости отзови доступ в ChatGPT Settings.")
            .setNegativeButton("Отмена",(d,w)->{})
            .setPositiveButton("Выйти",(d,w)->{
                if(activeRequest!=null && activeRequest.isAlive()) {
                    status.setText("Сначала отмени или заверши облачный запрос.");
                    return;
                }
                runBackground("Отключение аккаунта",()->{
                    core.logout(vault);
                    runOnUiThread(()->{
                        modelSlugs.clear();modelAdapter.clear();
                        status.setText("Локальные токены удалены с телефона.");
                    });
                });
            }).show();
    }
}
