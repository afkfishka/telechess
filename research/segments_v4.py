"""Reproduce category/event/latency splits: short/long, 2/3+ participants.

The original 100 gold cases are fixed; segmentation is an analysis of saved
predictions, not a way to tune the model on the holdout.
"""
import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "android-benchmark"
PC = ROOT / "pc-benchmark" / "raw" / "results"
OUT = ROOT / "research" / "SEGMENTS_V4.md"
FILES = [
    ("A55 Qwen3.5 2B Q4", SRC / "results/qwen35_2b_holdout_v4_60.json"),
    ("A55 Gemma 4 E2B Q4", SRC / "results/gemma4_holdout_v4_60.json"),
    ("A55 Ministral 3B Q4", SRC / "results/ministral3_3b_holdout_v4_60.json"),
    ("A55 Qwen3.5 4B Q4", SRC / "results/qwen35_4b_holdout_v4_60.json"),
    ("A55 Qwen3 2507 Q4", SRC / "results/qwen3_2507_holdout_v4_60.json"),
    ("PC Qwen3.5 4B Q4", PC / "pc_qwen35_4b_gpu_v4.json"),
    ("PC Gemma4 E2B Q4", PC / "pc_gemma4_e2b_gpu_v4.json"),
    ("PC Ministral3B Q4", PC / "pc_ministral3_3b_gpu_v4.json"),
]
EVENTS = {"brilliant", "great", "best", "excellent", "inaccuracy", "mistake", "miss", "blunder"}


def parse(row):
    try:
        o = json.loads(row.get("raw") or "null")
        return o if isinstance(o, dict) else {}
    except (ValueError, TypeError):
        return {}


def compute(rows, cases, key):
    groups = {}
    for r in rows:
        if r["id"] not in cases:
            continue
        c = cases[r["id"]]
        predicted = parse(r).get("category")
        if key == "length":
            group = "длинный (20–40)" if len(c["messages"]) >= 20 else "короткий (≤6)"
        elif key == "participants":
            authors = {m["who"] for m in c["messages"]}
            group = "группа (3+)" if len(authors) >= 3 else "1–2 человека"
        elif key == "label":
            group = c["gold"]["category"]
        else:
            raise ValueError(key)
        groups.setdefault(group, []).append((c, r, predicted))
    result = []
    for group, items in sorted(groups.items()):
        n = len(items)
        exact = sum(p == c["gold"]["category"] for c, _, p in items)
        tp = sum(c["is_interesting"] and p in EVENTS for c, _, p in items)
        fp = sum(not c["is_interesting"] and p in EVENTS for c, _, p in items)
        fn = sum(c["is_interesting"] and p not in EVENTS for c, _, p in items)
        f1 = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0
        temps = [r["seconds"] for _, r, _ in items if isinstance(r.get("seconds"), (int, float))]
        mean = round(statistics.mean(temps), 2) if temps else None
        invalid = sum(p is None for _, _, p in items)
        br = sum(p == "brilliant" and c["gold"]["category"] != "brilliant" for c, _, p in items)
        return_row = (group, n, exact, round(f1, 3), mean, br, invalid)
        result.append(return_row)
    return result


def main():
    cases = {c["id"]: c for c in json.loads((SRC / "holdout_v4.json").read_text(encoding="utf-8"))}
    lines = [
        "# Качество по длине и числу участников — v4",
        "",
        "Только сохранённые результаты 100 замороженных синтетических диалогов и их первые 60 фиксированных ID на A55. "
        "Подгруппы сделаны постфактум по длине и уникальным авторам, **не** являются новыми независимыми holdout. "
        "Различия по длине могут быть связаны со сложностью самих кейсов, числом токенов и выборкой. "
        "Сравнивать только одинаковые модели/подгруппы, учитывать число реально завершённых n. "
        "Суммы различных срезов равны n модели; не суммировать разные срезы между собой.",
        "",
        "| Модель | Признак | Группа | n | Exact | Event F1 | HTTP mean | Ложные brilliant | Ошибочный JSON |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, file in FILES:
        if not file.exists():
            lines.append(f"| {name} | — | — | 0 | — | — | — | — | — |")
            continue
        raw = json.loads(file.read_text(encoding="utf-8"))["results"]
        for key in ("length", "participants"):
            for group, n, exact, f1, mean, false_br, invalid in compute(raw, cases, key):
                time = f"{mean:.2f} с" if mean is not None else "—"
                lines.append(f"| {name} | {key} | {group} | {n} | {exact}/{n} | {f1:.3f} | {time} | {false_br} | {invalid} |")
    lines += [
        "",
        "Это описательная стратификация, не независимое доказательство причинно-следственного влияния длины. "
        "Особенно на незавершённых A55 сериях порядок сценариев фиксирован и первый n неслучаен. "
        "Идентификаторы автора и смысл объяснений проверяются отдельно; отсутствие неверного JSON не гарантирует безопасность оценки.",
    ]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(OUT)


if __name__ == "__main__":
    main()
