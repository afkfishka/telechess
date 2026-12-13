"""Sensitivity analysis against an AI secondary interpretation, NOT human truth.

Reads existing predictions and alternate labels only; never runs inference or
changes source corpus/gold. Reported alongside, never instead of, primary v4.
"""

import json
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
SRC = BASE / "android-benchmark"
PC = BASE / "pc-benchmark" / "raw" / "results"
OUT = BASE / "research" / "ADJUDICATION_SENSITIVITY_V4.md"
EVENTS = {"brilliant", "great", "best", "excellent", "inaccuracy", "mistake", "miss", "blunder"}
FILES = [
    ("Qwen3.5 2B Q4", "pc_qwen35_2b_gpu_v4.json"),
    ("Qwen3.5 4B Q4", "pc_qwen35_4b_gpu_v4.json"),
    ("Qwen3 4B 2507 Q4", "pc_qwen3_instruct2507_gpu_v4.json"),
    ("Gemma 4 E2B Q4", "pc_gemma4_e2b_gpu_v4.json"),
    ("Qwen3.5 4B Q3", "pc_qwen35_4b_q3_gpu_v4.json"),
    ("Ministral 3B Q4", "pc_ministral3_3b_gpu_v4.json"),
    ("LFM3 1.7B Q4 (base)", "pc_lfm3_17b_gpu_v4.json"),
    ("Qwen3.5 4B Q5", "pc_qwen35_4b_q5_gpu_v4.json"),
]


def metrics(rows, ref):
    preferred = accepted = original = tp = fp = fn = 0
    n = 0
    for r in rows:
        case = ref.get(r.get("id"))
        if not case:
            continue
        n += 1
        try:
            p = json.loads(r.get("raw") or "")
            guess = p.get("category")
        except (ValueError, TypeError, AttributeError):
            guess = None
        preferred += guess == case["independent_preferred"]
        accepted += guess in case["independent_acceptable"]
        original += guess == case["gold_category"]
        true_event = case["independent_preferred"] in EVENTS
        predicted_event = guess in EVENTS
        tp += true_event and predicted_event
        fp += not true_event and predicted_event
        fn += true_event and not predicted_event
    return n, original, preferred, accepted, round(2 * tp / (2 * tp + fp + fn), 4) if (tp or fp or fn) else 0


def main():
    audit = json.loads((SRC / "adjudication_v4.json").read_text(encoding="utf-8"))
    ref = {r["id"]: r for r in audit["cases"]}
    assert len(ref) == 100
    lines = ["# Влияние неоднозначности разметки на сравнительный рейтинг",
             "", "**Дополнительная оценка, а не новый основной benchmark.** Единственный другой рецензент — ИИ, который видел исходные gold, но не видел результаты моделей. Человеческой независимой разметки нет. Полученные предпочтительные и допустимые категории отражают возможную субъективность и не могут считаться истиной. Исходные `holdout_v4.json`, ответы моделей и общая рубрика v4 остались неизменны.",
             "", "| Windows CUDA, те же 100 ID | Исходная точная | Альтернативная предпочтительная | Альтернативная допустимая | F1 событий по альтернативной предпочтительной |",
             "| --- | ---: | ---: | ---: | ---: |"]
    for name, file in FILES:
        path = PC / file
        if not path.exists():
            continue
        n, original, preferred, accepted, f1 = metrics(json.loads(path.read_text(encoding="utf-8"))["results"], ref)
        lines.append(f"| {name} | {original}/{n} | {preferred}/{n} | {accepted}/{n} | {f1:.3f} |")
    lines += ["", "Интерпретация: один и тот же ответ может получить другой балл при другом обоснованном выборе границы между соседними категориями. Альтернативный `acceptable` — **не** разрешение считать любую оценку правильной, особенно когда меняется полярность или возникает ложный brilliant. Даже рост по альтернативной разметке **не** доказывает понимание реального Telegram-юмора или человеческое согласие. Для финальной калибровки нужны как минимум два независимых человека, не видящих ни gold, ни предсказаний модели.\n"]
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(OUT)


if __name__ == "__main__":
    main()
