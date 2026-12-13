"""Reproduce per-class precision/recall/F1 from frozen v4 synthetic results.

The original single-gold rubric is unchanged. An unanswered/invalid generation
counts as a classification failure rather than a prediction of 'none'.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "android-benchmark"
PC = ROOT / "pc-benchmark" / "raw" / "results"
sys.path.insert(0, str(SRC))
from holdout_eval import CATEGORIES

OUT = ROOT / "research" / "CATEGORY_DIAGNOSTICS_V4.md"
FILES = [
    ("A55 Gemma4 E2B Q4", SRC / "results/gemma4_holdout_v4_60.json", 60),
    ("A55 Qwen3.5 2B Q4", SRC / "results/qwen35_2b_holdout_v4_60.json", 60),
    ("A55 Qwen3.5 4B Q4", SRC / "results/qwen35_4b_holdout_v4_60.json", 19),
    ("A55 Ministral3 3B Q4", SRC / "results/ministral3_3b_holdout_v4_60.json", 20),
    ("A55 Qwen3 2507 Q4", SRC / "results/qwen3_2507_holdout_v4_60.json", 10),
    ("PC Qwen3.5 4B Q4", PC / "pc_qwen35_4b_gpu_v4.json", 100),
    ("PC Gemma4 E2B Q4", PC / "pc_gemma4_e2b_gpu_v4.json", 100),
    ("PC Ministral3 3B Q4", PC / "pc_ministral3_3b_gpu_v4.json", 100),
    ("PC Qwen3 2507 Q4", PC / "pc_qwen3_instruct2507_gpu_v4.json", 100),
    ("PC Qwen3.5 2B Q4", PC / "pc_qwen35_2b_gpu_v4.json", 100),
]


def load_prediction(row):
    if row.get("error"):
        return None
    try:
        p = json.loads(row.get("raw") or "null")
    except (TypeError, ValueError):
        return None
    if not isinstance(p, dict):
        return None
    pred = p.get("category")
    return pred if pred in CATEGORIES else None


def analysis(path, expected, corpus):
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data["results"]
    assert len(rows) == expected, (path, len(rows), expected)
    guessed = {}
    for row in rows:
        assert row["id"] in corpus and row["id"] not in guessed
        guessed[row["id"]] = load_prediction(row)
    categories = {}
    for label in CATEGORIES:
        gold_n = sum(corpus[k]["gold"]["category"] == label for k in guessed)
        pred_n = sum(v == label for v in guessed.values())
        tp = sum(v == label and corpus[k]["gold"]["category"] == label for k, v in guessed.items())
        precision = tp / pred_n if pred_n else 0
        recall = tp / gold_n if gold_n else 0
        f1 = 2 * tp / (gold_n + pred_n) if gold_n + pred_n else 0
        categories[label] = (gold_n, pred_n, tp, precision, recall, f1)
    present = [v[-1] for v in categories.values() if v[0] > 0]
    return {
        "n": len(guessed), "macro_f1_present_gold": sum(present) / len(present) if present else 0,
        "macro_f1_all_11": sum(v[-1] for v in categories.values()) / len(CATEGORIES),
        "no_answer": sum(v is None for v in guessed.values()),
        "classes": categories,
    }


def main():
    cases = {c["id"]: c for c in json.loads((SRC / "holdout_v4.json").read_text(encoding="utf-8"))}
    assert len(cases) == 100
    lines = [
        "# Качество всех 11 категорий: macro F1 и ошибки каждой метки",
        "",
        "Рассчитано **без новых запросов к моделям** из сохранённых JSON и первоначальных "
        "100 synthetic gold. 10 исходных шахматных категорий + техническое none. "
        "Macro-F1 усредняет F1 по 11 категориям с равным весом; для неполных серий "
        "отдельно приведено усреднение по категориям, присутствующим в gold этих n. "
        "При пустом ответе или HTTP-таймауте никакая категория не присваивается — "
        "это **ошибка**, а не корректный none. Не сравнивать 19 или 20 кейсов A55 "
        "с полными 60 и 100 по абсолютным качественным баллам.",
        "",
        "| Модель | Пройдено | Нет корректного ответа | Macro F1 11 классов | Macro F1 по присутствующим классам |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    results = []
    for name, file, expected in FILES:
        stats = analysis(file, expected, cases)
        lines.append(
            f"| {name} | {stats['n']} | {stats['no_answer']} | "
            f"{stats['macro_f1_all_11']:.3f} | {stats['macro_f1_present_gold']:.3f} |"
        )
        results.append((name, stats))
    for name, stats in results:
        lines += [
            "",
            f"## {name} ({stats['n']} сценариев)",
            "",
            "| Gold класс | Gold n | Предсказано n | Верно | Precision | Recall | F1 |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for label, (gold_n, pred_n, tp, precision, recall, f1) in stats["classes"].items():
            lines.append(f"| {label} | {gold_n} | {pred_n} | {tp} | {precision:.3f} | {recall:.3f} | {f1:.3f} |")
    lines += [
        "",
        "Macro-F1 не измеряет истинность объяснения, причинную относимость evidence, "
        "полноту важных событий и безопасность редких меток. Использовать вместе с "
        "event precision/recall/F1, target/author, false brilliant/blunder и аудитом текста. "
        "Единственная gold-разметка субъективна, вторая человеческая разметка отсутствует.",
    ]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(OUT)


if __name__ == "__main__":
    main()
