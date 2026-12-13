"""Paired uncertainty estimates on the *same* 100 synthetic gold cases.

Exploratory: resampling a deliberately curated corpus does not turn it into a
representative human-chat population. Never retunes, alters gold or infers.
"""
import json
import math
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PC = ROOT / "pc-benchmark" / "raw" / "results"
OUT = ROOT / "research" / "UNCERTAINTY_V4.md"
N = 100
RESAMPLES = 10000
SEED = 20261211
MODELS = [
    ("Qwen3.5 4B Q4", "pc_qwen35_4b_gpu_v4.json"),
    ("Gemma 4 E2B Q4", "pc_gemma4_e2b_gpu_v4.json"),
    ("Ministral 3B Q4", "pc_ministral3_3b_gpu_v4.json"),
    ("Qwen3.5 4B Q5", "pc_qwen35_4b_q5_gpu_v4.json"),
]
EVENTS = {"brilliant", "great", "best", "excellent", "inaccuracy", "mistake", "miss", "blunder"}


def f1(rows):
    tp = fp = fn = 0
    for r in rows:
        true, pred = r[1], r[2] in EVENTS
        tp += true and pred
        fp += not true and pred
        fn += true and not pred
    return 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0


def load(name, file, cases):
    raw = json.loads((PC / file).read_text(encoding="utf-8"))["results"]
    assert len(raw) == N, (name, len(raw))
    out = {}
    for row in raw:
        case = cases[row["id"]]
        try:
            p = json.loads(row.get("raw") or "null")
            cat = p.get("category") if isinstance(p, dict) else None
        except ValueError:
            cat = None
        out[row["id"]] = (cat == case["gold"]["category"], case["is_interesting"], cat)
    assert len(out) == N
    return out


def interval(xs):
    ys = sorted(xs)
    return (ys[int(.025 * len(ys))], ys[int(.975 * len(ys))])


def compare(name_a, data_a, name_b, data_b, ids):
    pairs = [(data_a[i], data_b[i]) for i in ids]
    wins_a = sum(a[0] and not b[0] for a, b in pairs)
    wins_b = sum(b[0] and not a[0] for a, b in pairs)
    discordant = wins_a + wins_b
    p = min(1.0, 2 * sum(math.comb(discordant, k) for k in range(min(wins_a, wins_b) + 1)) / (2 ** discordant)) if discordant else 1.0
    rng = random.Random(SEED + sum(ord(c) for c in name_a + name_b))
    strict_diffs = []
    f1_diffs = []
    for _ in range(RESAMPLES):
        chosen = [pairs[rng.randrange(N)] for __ in range(N)]
        strict_diffs.append(100 * sum(a[0] - b[0] for a, b in chosen) / N)
        f1_diffs.append(f1([a for a, _ in chosen]) - f1([b for _, b in chosen]))
    strict_delta = sum(a[0] - b[0] for a, b in pairs)
    f1_delta = f1([a for a, _ in pairs]) - f1([b for _, b in pairs])
    lo, hi = interval(strict_diffs)
    flo, fhi = interval(f1_diffs)
    return (f"| {name_a} − {name_b} | {strict_delta:+d} п.п. | {lo:+.1f}…{hi:+.1f} | "
            f"{wins_a}/{wins_b} | {p:.4f} | {f1_delta:+.3f} | {flo:+.3f}…{fhi:+.3f} |")


def main():
    cases = {c["id"]: c for c in json.loads((ROOT / "android-benchmark" / "holdout_v4.json").read_text(encoding="utf-8"))}
    ids = list(cases)
    assert len(ids) == N
    data = {n: load(n, f, cases) for n, f in MODELS}
    lines = [
        "# Парные интервалы неопределённости: модели Windows v4",
        "",
        f"Вспомогательный анализ, не новая независимая оценка. Все {N} фиксированных синтетических эпизодов; 10 000 парных bootstrap-ресемплингов с seed {SEED}. "
        "Исходные single-gold и RUBRIC не изменяются. Выборка намеренно составлена с необычными и сложными категориями, поэтому интервалы относятся только к такой эмпирической смеси, "
        "а не ко всем русским перепискам и не отражают субъективность человеческой разметки.",
        "",
        "| Пара (A − B) | Δ строгой категории (из100) | 95% парный bootstrap, п.п. | A-only/B-only верны | McNemar exact p | Δ Event F1 | 95% парный bootstrap F1 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for a, b in [
        ("Gemma 4 E2B Q4", "Qwen3.5 4B Q4"),
        ("Ministral 3B Q4", "Qwen3.5 4B Q4"),
        ("Ministral 3B Q4", "Gemma 4 E2B Q4"),
        ("Qwen3.5 4B Q5", "Qwen3.5 4B Q4"),
    ]:
        lines.append(compare(a, data[a], b, data[b], ids))
    lines += [
        "",
        "Пояснение: McNemar проверяет лишь разницу числа точных исходных категорий на совпадающих случаях. "
        "p-значения показаны как диагностические, без корректировки на множественные сравнения и без права объявлять доказанного универсального победителя. "
        "Bootstrap для F1 парный, но на малой искусственной выборке редкие ошибки имеют высокую дисперсию. "
        "Не подгонять гиперпараметры на этом же holdout. Независимая разметка двумя людьми и новый закрытый контрольный набор необходимы."
    ]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(OUT)

if __name__ == "__main__":
    main()
