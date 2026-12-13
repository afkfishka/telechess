"""Reproducible paired comparisons for *completed* A55 60-case experiments.

Does not modify the original benchmark, prompts, gold or raw results.
Skips incomplete comparison pairs, never ranks 19 against 60.
"""
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "android-benchmark"
RESULTS = SRC / "results"
OUT = ROOT / "research" / "PAIRED_PHONE_V4.md"
N = 60
REPS = 10000
SEED = 20261211
EVENTS = {"brilliant", "great", "best", "excellent", "inaccuracy", "mistake", "miss", "blunder"}
FILES = [
    ("Gemma4 E2B Q4", "gemma4_holdout_v4_60.json"),
    ("Qwen3.5 4B Q4", "qwen35_4b_holdout_v4_60.json"),
    ("Qwen3.5 2B Q4", "qwen35_2b_holdout_v4_60.json"),
]


def load(name, file, cases):
    p = RESULTS / file
    data = json.loads(p.read_text(encoding="utf-8"))
    if len(data["results"]) != N:
        return None
    result = {}
    for r in data["results"]:
        try:
            p = json.loads(r.get("raw") or "null")
        except ValueError:
            p = {}
        cat = p.get("category") if isinstance(p, dict) else None
        c = cases[r["id"]]
        result[r["id"]] = dict(correct=cat == c["gold"]["category"], cat=cat,
                                event=c["is_interesting"], latency=r.get("seconds"))
    assert len(result) == N
    return result


def f1(rows):
    tp = sum(r["event"] and r["cat"] in EVENTS for r in rows)
    fp = sum(not r["event"] and r["cat"] in EVENTS for r in rows)
    fn = sum(r["event"] and r["cat"] not in EVENTS for r in rows)
    return 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0


def ci(vals):
    a = sorted(vals)
    return a[int(.025 * len(a))], a[int(.975 * len(a))]


def compare(name_a, a, name_b, b, ids):
    rows = [(a[i], b[i]) for i in ids]
    wins_a = sum(x["correct"] and not y["correct"] for x, y in rows)
    wins_b = sum(y["correct"] and not x["correct"] for x, y in rows)
    exact_diff = sum(x["correct"] - y["correct"] for x, y in rows)
    f1_diff = f1([x for x, _ in rows]) - f1([y for _, y in rows])
    rng = random.Random(SEED + sum(ord(c) for c in name_a + name_b))
    exact_boot = []
    f1_boot = []
    for _ in range(REPS):
        chosen = [rows[rng.randrange(N)] for j in range(N)]
        exact_boot.append(sum(x["correct"] - y["correct"] for x, y in chosen))
        f1_boot.append(f1([x for x, _ in chosen]) - f1([y for _, y in chosen]))
    xlo, xhi = ci(exact_boot)
    flo, fhi = ci(f1_boot)
    return (f"| {name_a} − {name_b} | {exact_diff:+d}/{N} | "
            f"{xlo:+d}…{xhi:+d} | {wins_a}/{wins_b} | {f1_diff:+.3f} | {flo:+.3f}…{fhi:+.3f} |")


def main():
    selection = json.loads((SRC / "study_selection_v4.json").read_text(encoding="utf-8"))["ids"]
    cases = {c["id"]: c for c in json.loads((SRC / "holdout_v4.json").read_text(encoding="utf-8"))}
    assert len(selection) == N == len(set(selection))
    data = {n: load(n, f, cases) for n, f in FILES}
    lines = [
        "# Физический A55: парная неопределённость на одних 60 случаях",
        "",
        "Только завершённые A55 CPU-кейсы, сопоставленные по одним и тем же 60 ID, same GGUF Q4, "
        "ctx2048, temp0, max192. 10 000 парных bootstrap с фиксированным seed 20261211. "
        "Это сравнение на искусственной и целенаправленно стратифицированной выборке, "
        "не статистика реального Telegram и не независимая человеческая разметка.",
        "",
        "| Пара A−B | Δ strict, случаев | 95% bootstrap, случаев | Только A / только B верны | Δ F1 событий | 95% bootstrap F1 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for a, b in [
        ("Gemma4 E2B Q4", "Qwen3.5 4B Q4"),
        ("Gemma4 E2B Q4", "Qwen3.5 2B Q4"),
        ("Qwen3.5 4B Q4", "Qwen3.5 2B Q4"),
    ]:
        if data[a] is None or data[b] is None:
            lines.append(f"| {a} − {b} | — | — | — | — | — |")
        else:
            lines.append(compare(a, data[a], b, data[b], selection))
    lines += [
        "",
        "Пожалуйста, не превращайте интервалы из специально выбранных 60 в доказательство точности "
        "для всех живых диалогов. Разница в strict не означает безопасность редких brilliant/blunder; "
        "анализируйте их и автор/evidence отдельно. "
        "При незавершённом файле (например, Qwen3.5 4B 19/60) соответствующая пара "
        "выводится прочерками. Gemma 60/60 и Qwen3.5 2B 60/60 сопоставляются "
        "на одних и тех же ID; это корректная парность, но не гарантирует качество реальных чатов.",
    ]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(OUT)


if __name__ == "__main__":
    main()
