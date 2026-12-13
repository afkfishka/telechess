"""Regenerate the v4 measured-data report from raw saved inference files.

No model runs, no network, no modification of the frozen corpus, and no
post-hoc adjustment of labels. Missing model runs are explicitly marked.
"""

import json
import math
import statistics
import sys
from collections import Counter
from pathlib import Path


PROJECT = Path(__file__).resolve().parents[1]
SRC = PROJECT / "android-benchmark"
sys.path.insert(0, str(SRC))
from holdout_eval import score_case
PC = PROJECT / "pc-benchmark"
DEST = Path(__file__).parent / "RESULTS_V4.md"
CORPUS = json.loads((SRC / "holdout_v4.json").read_text(encoding="utf-8"))
BY_ID = {c["id"]: c for c in CORPUS}
SELECTION = json.loads((SRC / "study_selection_v4.json").read_text(encoding="utf-8"))
SELECTED = set(SELECTION["ids"])
EVENTS = {"brilliant", "great", "best", "excellent", "inaccuracy", "mistake", "miss", "blunder"}
MODEL_FILES = [
    ("A55 Qwen3.5 2B", SRC / "results" / "qwen35_2b_holdout_v4_60.json"),
    ("A55 Qwen3.5 4B", SRC / "results" / "qwen35_4b_holdout_v4_60.json"),
    ("A55 Gemma 4 E2B", SRC / "results" / "gemma4_holdout_v4_60.json"),
    ("A55 Qwen3 4B 2507", SRC / "results" / "qwen3_2507_holdout_v4_60.json"),
    ("A55 Ministral 3B", SRC / "results" / "ministral3_3b_holdout_v4_60.json"),
    ("RTX Qwen3.5 2B", PC / "raw" / "results" / "pc_qwen35_2b_gpu_v4.json"),
    ("RTX Qwen3.5 4B", PC / "raw" / "results" / "pc_qwen35_4b_gpu_v4.json"),
    ("RTX Qwen3 4B 2507", PC / "raw" / "results" / "pc_qwen3_instruct2507_gpu_v4.json"),
    ("RTX Gemma 4 E2B", PC / "raw" / "results" / "pc_gemma4_e2b_gpu_v4.json"),
    ("RTX Qwen3.5 4B Q3_K_M", PC / "raw" / "results" / "pc_qwen35_4b_q3_gpu_v4.json"),
    ("RTX Ministral 3B Q4", PC / "raw" / "results" / "pc_ministral3_3b_gpu_v4.json"),
    ("RTX LFM3 1.7B Q4 (base)", PC / "raw" / "results" / "pc_lfm3_17b_gpu_v4.json"),
    ("RTX Qwen3.5 4B Q5_K_M", PC / "raw" / "results" / "pc_qwen35_4b_q5_gpu_v4.json"),
]
WINDOWS_START = 5


def optional(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def pct(n, den):
    return f"{100*n/den:.1f}%" if den else "—"


def quantile(values, q):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered)*q)-1)]


def analyze(data, scope="selected"):
    if data is None:
        return None
    cases = data.get("results") or data.get("cases") or []
    if scope == "selected":
        cases = [row for row in cases if row.get("id") in SELECTED]
    tp = fp = fn = tn = 0
    strict = accepted = fmt = id_ok = author_ok = none = rare_fp = rare_fn = 0
    false_brilliant = false_blunder = none_gold_correct = none_gold_n = 0
    evidence_f1 = []
    lengths = []
    latency = []
    long = []
    for row in cases:
        c = BY_ID.get(row["id"])
        if not c:
            continue
        gold = c["gold"]
        t0 = len(c["messages"])
        long.append(t0 >= 20)
        # Always reuse the unchanged v4 primary scorer, including strict schema
        # checks. A raw string category in an invalid response is NOT an event.
        scored = score_case(c, row)
        valid = scored["format_ok"]
        fmt += valid
        cat = scored["category"]
        strict += scored["category_exact"]
        accepted += scored["category_accepted"]
        author_ok += scored["author_ok"]
        id_ok += scored["target_id_ok"]
        none += cat == "none"
        none_gold_n += gold["category"] == "none"
        none_gold_correct += scored["category_exact"] and gold["category"] == "none"
        false_brilliant += cat == "brilliant" and not scored["category_accepted"]
        false_blunder += cat == "blunder" and not scored["category_accepted"]
        rare_fp += cat in {"brilliant", "blunder"} and not scored["category_accepted"]
        rare_fn += gold["category"] in {"brilliant", "blunder"} and cat != gold["category"]
        actual_event = bool(c["is_interesting"])
        predicted_event = scored["event_predicted"]
        if predicted_event and actual_event: tp += 1
        elif predicted_event and not actual_event: fp += 1
        elif not predicted_event and actual_event: fn += 1
        else: tn += 1
        if actual_event:
            evidence_f1.append(scored["evidence_f1"])
        latency.append(float(row.get("seconds", 0)))
        lengths.append(t0)
    n = len(cases)
    return {"n": n, "strict": strict, "accepted": accepted,
            "fmt": fmt, "author": author_ok, "target": id_ok, "none": none,
            "rare_fp": rare_fp, "rare_fn": rare_fn,
            "false_brilliant": false_brilliant, "false_blunder": false_blunder,
            "none_gold_correct": none_gold_correct, "none_gold_n": none_gold_n,
            "tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "event_f1": 2*tp/(2*tp+fp+fn) if (2*tp+fp+fn) else 0,
            "event_precision": tp/(tp+fp) if tp+fp else 0,
            "event_recall": tp/(tp+fn) if tp+fn else 0,
            "evidence_mean": statistics.mean(evidence_f1) if evidence_f1 else 0,
            "mean_sec": statistics.mean(latency) if latency else None,
            "median_sec": statistics.median(latency) if latency else None,
            "p90_sec": quantile(latency, .9), "long_n": sum(long)}


def telemetry(key):
    p = SRC / "results" / (key + "_v4_telemetry.jsonl")
    if key == "qwen35_2b":
        p = SRC / "results" / "qwen35_2b_v4_telemetry.jsonl"
    if not p.exists():
        return "—"
    try:
        data = [json.loads(row) for row in p.read_text(encoding="utf-8").splitlines() if row]
        rows = [r for r in data if r.get("VmRSS_kB") is not None]
        if not rows:
            return "нет данных"
        return f"RSS max {max(x['VmRSS_kB'] for x in rows)/1024:.0f} MiB; swap max {max(x['VmSwap_kB'] or 0 for x in rows)/1024:.0f} MiB; max T {max(x.get('temperature_c') or 0 for x in rows):.1f}°C; min available {min(x['MemAvailable_kB'] for x in rows if x.get('MemAvailable_kB') is not None)/1024:.0f} MiB"
    except Exception as exc:
        return f"некорректная телеметрия: {exc}"


def load(key):
    f = SRC / "results" / (key + "_load_v4.json")
    d = optional(f)
    return f"{d['cold_load_seconds']:.1f} с" if d and d.get("cold_load_seconds") else "—"


def speed_table():
    rows = []
    for name in ("2b", "4b", "instruct2507"):
        vals = []
        for backend in ("cpu", "gpu"):
            f = PC / "raw" / f"perf_{name}_{backend}.json"
            d = optional(f)
            if d and d.get("exit_code") == 0:
                try:
                    entries = json.loads(d.get("stdout") or "[]")
                    pp = next(x["avg_ts"] for x in entries if x.get("n_prompt") == 128)
                    tg = next(x["avg_ts"] for x in entries if x.get("n_gen") == 32)
                    vals.append(f"{pp:.1f} / {tg:.1f}")
                except Exception:
                    vals.append("ошибка чтения")
            else:
                vals.append("—")
        rows.append(f"| {name} | {vals[0]} | {vals[1]} |")
    return "\n".join(rows)


def main():
    lines = ["# БРИИИЛИАНТ — результаты исследования v4",
             "", "Генерируется из сохранённых JSON-файлов по `python research/make_report_v4.py`; ",
             "промпты, классы, ответы и исходная разметка при этом **не меняются**. Исследование на синтетических русских диалогах, без доступа к Telegram.",
             "", f"Слепой к ответам моделей корпус: `holdout_v4.json`, SHA256 `{SELECTION['corpus_sha256']}`; всего 100, основное парное сравнение {SELECTION['count']} (32 длинных, 22 групповых, все десять классов и техническое none).",
             "Подвыборка 60 добавляет к первым 50 десять заранее известных по Gold редких классов; после начала первых запросов на A55, но без использования ответов моделей для выбора. Все проверки проведены на реальном железе и фиксированной рубрике v4 с JSON Schema, когда указан результат.",
             "", "## Парная сравнительная выборка (одинаковые 60 IDs)", "",
             "Столбец `n` указывает реально завершённые кейсы; **сравнение точности между неполными сериями недопустимо**. Strict означает единственную метку автора gold; adjacent и независимая оценка пояснений — отдельные проверки.",
             "**Почему часть A55-серий неполна:** Ministral3 3B была **намеренно остановлена после 20/60** из-за HTTP mean 43.8 с, p90 62 с и VmHWM ~3.87 GiB, чтобы приоритетно завершить сравнение Qwen3.5 4B/Gemma. Это операторское ограничение практической пригодности, не подтверждённый OOM; основание записано в `android-benchmark/results/ministral3_3b_early_stop_v4.json`. Qwen3 2507 сначала остановилась непредвиденно после 10/60, первопричина не установлена. Нельзя считать ни один из этих n полным тестом качества.",
             "", "| Устройство / модель | n из 60 | Strict | Event F1 | Ложных B!!/?? | `none` по gold | ID / автор | Evidence F1¹ | Задержка p50 / p90 |", "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for name, file in MODEL_FILES:
        s = analyze(optional(file))
        if not s:
            lines.append(f"| {name} | — | — | — | — | — | — | — | — | — |")
            continue
        ms = f"{s['median_sec']:.1f} / {s['p90_sec']:.1f} с" if s["median_sec"] is not None else "—"
        lines.append(f"| {name} | {s['n']} | {s['strict']}/{s['n']} ({pct(s['strict'],s['n'])}) | "
                     f"{s['event_f1']:.3f} | {s['false_brilliant']}/{s['false_blunder']} | {s['none_gold_correct']}/{s['none_gold_n']} | {s['target']}/{s['n']} / {s['author']}/{s['n']} | "
                     f"{s['evidence_mean']:.3f} | {ms} |")
    lines += ["", "¹ Evidence F1 — автоматическое совпадение ID с эталонной разметкой **только среди значимых gold событий**; оно не доказывает правильность самого объяснения. Объяснения требуют смыслового прочтения.",
              "", "⚠️ Для неполных серий (например, остановка из-за памяти или процесса) числа показывают только завершённые эпизоды, но не используются для ранжирования качества на равных с 60/60.",
              "", "## Windows CUDA: полные 100 сценариев", "",
              "| Модель | Пройдено | Точная метка | Event F1 | Ложные brilliant/blunder | Gold `none` верно | Задержка p50 / p90 |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for name, file in MODEL_FILES[WINDOWS_START:]:
        s = analyze(optional(file), "all")
        if not s:
            lines.append(f"| {name} | — | — | — | — | — | — |")
        else:
            lines.append(f"| {name} | {s['n']} | {s['strict']}/{s['n']} | {s['event_f1']:.3f} | {s['false_brilliant']}/{s['false_blunder']} | {s['none_gold_correct']}/{s['none_gold_n']} | {s['median_sec']:.2f} / {s['p90_sec']:.2f} с |")
    lines += ["", "## Производительность Windows, llama-bench", "",
              "Формат значения: обработка 128 входных / генерация 32 выходных токенов в секунду, короткий тест, два повтора, 6 CPU потоков; RTX 2060 6 ГБ. Не равен полному времени ответа в Telegram.",
              "", "| GGUF Q4_K_M | Только CPU, ток/с | CUDA, ток/с |", "| --- | ---: | ---: |", speed_table(),
              "", "## Android: память и холодная загрузка", "",
              "| Модель | Телеметрия | Холодный запуск llama-server² |",
              "| --- | --- | ---: |"]
    for key in ("qwen35_2b", "qwen35_4b", "gemma4", "qwen3_2507", "ministral3_3b"):
        lines.append(f"| {key} | {telemetry(key)} | {load(key)} |")
    lines += ["", "² Холодный запуск — запуск нового серверного процесса и загрузка весов до ответа `/health`. Передача модели с ПК по USB измерена отдельно и не включена в задержку; в готовом APK модель уже будет храниться локально.",
              "", "## Примечания по качеству", "",
              "- Старое 9/10 Qwen3.5 4B получено по короткой v3 рубрике и **не переносится** в v4; модель может ошибаться в точности категории, особенно в редком `brilliant`, даже при правильных ID.",
              "- Контроль Qwen3.5 4B с меньшим Q3_K_M на той же сотне дал 21/100 exact, event F1 0.7455 и 16 ложных brilliant против 26/100, F1 0.8333 и 10 ложных brilliant на Q4_K_M; меньший вес не стал более надёжным классификатором.",
              "- Gemma 4 E2B дала 29/100 exact и ноль ложных brilliant на основном Windows тесте, но **6 ложных brilliant на 14 red-team сценах**; подробно в `pc-benchmark/REPORT.md` и `research/EXPLANATIONS_GEMMA4_V4.md`.",
              "- Двухэтапный локальный критик Qwen3.5 4B отверг все 10 ложных редких оценок, но вместе с ними все 4 верные; это **не улучшение распознавания редких категорий** (`research/RARE_CRITIC_V4.md`).",
              "- Независимая рецензия ИИ исходной разметки предпочла другую категорию в 18/100 эпизодов, но не является второй человеческой разметкой (`research/ADJUDICATION_V4.md`).",
              "- Дополнительная Ministral 3B Q4 получила 36/100 exact, 19/20 правильных none и только 1 ложный brilliant, однако event recall 0.5536 (25 событий пропущены), ID/автор 91/96; см. `research/EXPLANATIONS_MINISTRAL_V4.md`.",
              "- Отдельная базовая LFM3 1.7B Q4 в этой конфигурации почти всегда возвращала brilliant и дала 86 ложных brilliant из 100; это **не** основание судить обо всех инструкционных версиях LFM.",
              "- Отдельный аудит 22 эпизодов Qwen3.5 4B CUDA (`research/EXPLANATIONS_AUDIT_V4.md`) обнаружил минимум четыре семантически проблемных объяснения, и лишь 4/22 ответов ссылались в evidence на сообщение после цели. Это не статистика всех переписок.",
              "- Категории весьма субъективны. Золотая разметка синтетического набора ещё не имеет согласованного набора ответов независимых людей. Частичный балл для соседних категорий рассчитывает `android-benchmark/score_soft_v4.py`; нельзя объявлять его точностью понимания эмоций.",
              "- Автоматический `safe_auto_policy` (`android-benchmark/simulate_policy_v4.py`) отбрасывает редкие категории и ответы без подтверждений: ложные brilliant снижаются, но recall также может резко упасть. Для готового решения нужен отдельный осмысленный контроль доказательств, а не только фильтр классов.",
              "- Для Android сравниваются реальные CPU GGUF; Vulkan Compute поддержан ОС, но GPU backend и доступность NNAPI/NPU для GGUF не подтверждены. Модельный сервис не интегрирован в Telegram или Android APK.",
              "", "## Исходники и ограничение интерпретации", "",
              "`android-benchmark/holdout_v4.json`, `holdout_eval.py`, `study_selection_v4.json`, `score_soft_v4.py`, `simulate_policy_v4.py`, `telemetry_v4.py`, `orchestrate_v4.py`; `pc-benchmark/run_quality.py`, `run_perf.py` и `pc-benchmark/raw/`. Отчёт по облаку: `cloud-research/REPORT.md`; продуктовая архитектура: `research/ARCHITECTURE.md`. Облачный inference не выполнялся: нет подключённых ключей и разрешения на передачу личных текстов.",
              "", "**Этот отчёт машинно пересчитывает фактические данные; отсутствующие измерения намеренно показаны прочерками.**\n"]
    DEST.write_text("\n".join(lines), encoding="utf-8")
    print(f"Updated {DEST} lines={len(lines)}")


if __name__ == "__main__":
    main()
