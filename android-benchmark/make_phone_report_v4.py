"""Rebuild A55-only results from saved synthetic benchmark JSON/telemetry."""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RESULTS = HERE / "results"
OUTPUT = HERE / "PHONE_RESULTS_V4.md"
sys.path.insert(0, str(HERE))
from analyze_resources_v4 import inspect

MODELS = [
    ("Gemma 4 E2B Q4_K_M", "gemma4", 3462680032),
    ("Qwen3.5 4B Q4_K_M", "qwen35_4b", 3013027808),
    ("Ministral 3B Instruct 2512 Q4_K_M", "ministral3_3b", 2146498528),
    ("Qwen3 4B Instruct 2507 Q4_K_M", "qwen3_2507", 2497280736),
    ("Qwen3.5 2B Q4_K_M", "qwen35_2b", 1396198496),
]


def load(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def fmt(value, suffix="", n=1):
    if value is None:
        return "—"
    return f"{value:.{n}f}{suffix}"


def main():
    cases = {c["id"]: c for c in load(HERE / "holdout_v4.json")}
    resources = {key: inspect(key) for _, key, _ in MODELS}
    lines = [
        "# Физический Samsung Galaxy A55: независимый бенчмарк v4",
        "",
        "Дата исследования: 11 декабря 2026 года. Смартфон SM-A556E, Android 16, Exynos 1480, 8 ГБ RAM; "
        "реальный inference на CPU ARM64 llama.cpp b13146, root не нужен. Android Xclipse GPU/Vulkan и NPU "
        "**не проверены**. ADB нужен для доставки временных synthetic-кейсов и телеметрии в лаборатории; "
        "это **не** работающий офлайн-клиент без компьютера, хотя все веса и вычисления находятся на самом телефоне.",
        "",
        "Сравнение: фиксированные 60 ID из замороженной сотни, 2048 контекст, -t4 -tb4, один slot, "
        "JSON Schema пяти полей, temperature0, max192, reasoning off. "
        "Важность события и точная gold-категория оцениваются **раздельно**. "
        "Размер GGUF — дисковый, VmHWM — пик оперативной памяти процесса, общий MemAvailable — "
        "оставшаяся системная память; это разные величины.",
        "",
        "## Качество и задержка",
        "",
        "| Модель | n/60 | Exact | Event precision/recall/F1 | False Brilliant/Blunder | Correct none из gold | Автор / ID (из n) | HTTP mean/p90 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, key, size in MODELS:
        d = load(RESULTS / f"{key}_holdout_v4_60.json")
        rows = d.get("results", [])
        if not rows:
            lines.append(f"| {name} | 0/60 | — | — | — | — | — | — |")
            continue
        s = d["summary"]
        tested_none = sum(cases[r["id"]]["gold"]["category"] == "none" for r in rows)
        actual_none = sum(
            (lambda p: isinstance(p, dict) and p.get("category") == "none")(parse(r.get("raw")))
            and cases[r["id"]]["gold"]["category"] == "none" for r in rows
        )
        e = s["event"]
        lines.append(
            f"| {name} | {len(rows)}/60 | {s['category_exact']}/{len(rows)} | "
            f"{e['precision']:.3f}/{e['recall']:.3f}/{e['f1']:.3f} | "
            f"{s['false_brilliant']}/{s['false_blunder']} | {actual_none}/{tested_none} | "
            f"{s['author_correct']}/{len(rows)} / {s['target_id_correct']}/{len(rows)} | "
            f"{s['seconds']['mean']:.2f} / {s['seconds']['p90']:.2f} с |"
        )
    lines += [
        "",
        "**Неполный n не сравним с полными 60**, даже если поле F1 уже посчитано. "
        "Выборка стратифицирована по первоначальному gold и содержит более сложные случаи, чем старые десять примеров. "
        "Ни модельное объяснение, ни существующие evidence ID не гарантируют корректность контекстного смысла.",
        "",
        "**Qwen3.5 4B Q4 остановилась досрочно при memory pressure после 19/60**, "
        "из них **4 ответа завершились HTTP-таймаутами 240 с**. Средняя задержка "
        "**114,35 с** включает эти таймауты. На максимуме активная подкачка "
        "достигла **5016 MiB VmSwap**, системная доступная память — минимум **537 MiB**; "
        "последняя треть декодирования в среднем **1,70 tok/s** вместо **3,89 tok/s** "
        "в первой трети (один запрос всего **0,51 tok/s**). Это реальный сбой "
        "устойчивости на данной CPU-конфигурации A55, **не доказанный Android OOM kill**. "
        "Результат 1/19 exact нельзя называть качеством Qwen на полном 60-case holdout. "
        "Не повторять большую серию на A55 без нового безопасного профиля памяти.",
        "",
        "**Ministral 3B была преднамеренно остановлена после 20/60** из-за задержки "
        "около 44 с в среднем и расхода RAM ~3,9 ГиБ: приоритет отдан полному сравнению "
        "Qwen3.5 4B/Gemma. Это операторский stop, **не подтверждённый Android OOM**. "
        "Причины и способ остановки сохранены в `results/ministral3_3b_early_stop_v4.json`. "
        "Qwen3 4B 2507 неполна по другой причине — ранний непредвиденный выход процесса; "
        "точная первопричина из доступных данных не установлена.",
        "",
        "## Память, холодная загрузка, температура и CPU throughput",
        "",
        "| Модель | Размер GGUF | Cold load | VmHWM peak | VmSwap peak | Min системно свободно | Battery temp min…max | Decode / prefill TPS |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, key, size in MODELS:
        r = resources[key]
        t = r["battery_temperature_C"]
        cold = fmt(r["cold_load_s"], " с", 2)
        mem = fmt(r["hwm_peak_MiB"], " MiB", 0)
        swap = fmt(r["swap_peak_MiB"], " MiB", 0)
        avail = fmt(r["mem_available_min_MiB"], " MiB", 0)
        temp = f"{fmt(t['min'], ' °C')}…{fmt(t['max'], ' °C')}" if t["min"] is not None else "—"
        decode = fmt(r["decode_tokens_s"]["mean"], " tok/s", 2)
        prefill = fmt(r["prefill_tokens_s"]["mean"], " tok/s", 1)
        lines.append(f"| {name} | {size / 1e9:.2f} GB | {cold} | {mem} | {swap} | {avail} | {temp} | {decode} / {prefill} |")
    lines += [
        "",
        "Cold load начинается после доставки GGUF на телефон и заканчивается готовностью /health; это не "
        "время копирования веса и не время первой генерации. Измерения батареи относятся к "
        "показаниям BatteryManager/ADB, не к температуре CPU-ядер и не доказывают отсутствие thermal throttling; "
        "профиль ambient и memory pressure других приложений не контролировался. "
        "Android NPU/GPU не измерялись. Batch-параметры llama.cpp оставались штатными (доказательств ускорения "
        "от изменения -b/-ub на этом устройстве нет). Дополнительные cold-load по возобновлённым "
        "сериям см. resource_summary_v4.json, не усредняйте их с первым стартом бесконтрольно.",
        "",
        "**Выбор для исследовательского Android CPU-прототипа: Gemma 4 E2B Q4_K_M** "
        "как единственная из больших моделей, завершившая 60/60 с приемлемым профилем "
        "время/память на этом телефоне. Она **не является надёжным автоматическим оценщиком** "
        "из-за 0/14 правильных `none` и смысловых ошибок. Кандидат на технический "
        "облегчённый fallback Qwen3.5 2B Q4_K_M работает 60/60, но 7/60 strict и "
        "8 ложных brilliant исключают автоматическую публикацию: только ручной "
        "экспериментальный анализ; при низкой памяти безопаснее пропуск оценки.",
        "",
        "## Рабочие ограничения",
        "",
        "В A55 эмуляторе клиента **не** проводились end-to-end offline испытания, не собирался APK. "
        "Собственные GGUF и ARM64 runtime в тестах запускались с доступом через USB localhost только "
        "для пересылки синтетических задач, без личных Telegram-чатов и внешних API. "
        "Фоновый жизненный цикл Android, штатные переключения сети, режим экономии энергии и "
        "прерывания приложений должны проверяться позже при реализации клиента. "
        "Не загружать одновременно две большие LLM на A55. При низкой батарее, памяти или высокой "
        "температуре откладывать анализ. Из-за неверных brilliant и неспособности различать none нельзя "
        "превращать эти результаты в безусловные автоматические значки.",
        "",
        "Сырьё: results/*holdout_v4_60.json, results/*_v4_telemetry.jsonl, results/*_server_v4*.log, "
        "results/*_load_v4*.json; параметры/скрипты orchestrate_v4.py, holdout_eval.py. "
        "Исторические v3 данные в RESEARCH_FINAL.md и results/ не изменены.",
    ]
    OUTPUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(OUTPUT)


def parse(raw):
    try:
        return json.loads(raw or "null")
    except (ValueError, TypeError):
        return None


if __name__ == "__main__":
    main()
