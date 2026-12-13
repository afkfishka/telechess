package org.brilliant.identity;

import android.content.Context;
import android.content.SharedPreferences;
import org.json.JSONObject;
import java.io.IOException;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.TimeZone;

/** Private-app metadata only. Never stores tokens, messages or model output.
 * The returned token counts are NOT the ChatGPT Plus allowance/remaining quota.
 */
final class LocalUsage {
    private LocalUsage() {}
    private static SharedPreferences prefs(Context context) {
        return context.getApplicationContext().getSharedPreferences("synthetic-local-usage",
               Context.MODE_PRIVATE);
    }
    private static String today() {
        SimpleDateFormat date = new SimpleDateFormat("yyyy-MM-dd", Locale.ROOT);
        date.setTimeZone(TimeZone.getTimeZone("UTC"));
        return date.format(new Date());
    }
    static synchronized void begin(Context context) throws Exception {
        SharedPreferences p=prefs(context);
        long now=System.currentTimeMillis();
        int todayCount=today().equals(p.getString("date",""))
                ?p.getInt("today_count",0):0;
        if(todayCount>=8)throw new SecurityException("Локальный лимит: 8 попыток в сутки (не Plus quota)");
        if(now-p.getLong("last_start",0)<30000)
            throw new SecurityException("Локальная пауза между попытками: 30 секунд");
        if(!p.edit().putString("date",today()).putInt("today_count",todayCount+1)
           .putLong("last_start",now).putInt("started",p.getInt("started",0)+1).commit())
            throw new IOException("Unable to persist local request attempt");
    }
    static synchronized void finish(Context context, String status, JSONObject usage) throws Exception {
        SharedPreferences p=prefs(context);
        SharedPreferences.Editor e=p.edit();
        if("completed".equals(status))e.putInt("completed",p.getInt("completed",0)+1);
        else if("cancelled".equals(status))e.putInt("cancelled",p.getInt("cancelled",0)+1);
        else e.putInt("failed",p.getInt("failed",0)+1);
        if(usage!=null && usage.has("input_tokens")&&usage.has("output_tokens")
          &&usage.has("total_tokens")) {
            long input=usage.getLong("input_tokens"), output=usage.getLong("output_tokens"),
                 total=usage.getLong("total_tokens");
            if(input>=0&&output>=0&&total>=0) {
                e.putLong("input_tokens",p.getLong("input_tokens",0)+input);
                e.putLong("output_tokens",p.getLong("output_tokens",0)+output);
                e.putLong("total_tokens",p.getLong("total_tokens",0)+total);
                e.putInt("with_reported_usage",p.getInt("with_reported_usage",0)+1);
            }
        }
        if(!e.commit())throw new IOException("Unable to persist local usage");
    }
    static synchronized String summary(Context context) {
        SharedPreferences p=prefs(context);
        int reported=p.getInt("with_reported_usage",0);
        return "Только локальные попытки, НЕ официальный остаток ChatGPT Plus.\n"
             +"Начато: "+p.getInt("started",0)+"; завершено: "+p.getInt("completed",0)
             +"; ошибка: "+p.getInt("failed",0)+"; отменено: "+p.getInt("cancelled",0)+".\n"
             +"Число запросов с подтверждёнными API token counts: "+reported+".\n"
             +(reported>0
                ?"Всего API-reported input/output/total tokens: "
                   +p.getLong("input_tokens",0)+"/"+p.getLong("output_tokens",0)+"/"
                   +p.getLong("total_tokens",0)
                :"Число токенов API пока не вернуло (0 не означает бесплатность).")
             +"\nОфициальное использование: ChatGPT → Settings → Usage.";
    }
}
