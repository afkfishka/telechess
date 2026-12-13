"""Read-only cross-device v4 comparison, paired only by identical synthetic IDs."""

import json
import statistics
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
A55 = BASE / "android-benchmark" / "results"
RTX = BASE / "pc-benchmark" / "raw" / "results"
OUT = BASE / "research" / "CROSS_DEVICE_V4.md"
MODELS = [
    ("Qwen3.5 2B Q4", "qwen35_2b_holdout_v4_60.json", "pc_qwen35_2b_gpu_v4.json"),
    ("Qwen3.5 4B Q4", "qwen35_4b_holdout_v4_60.json", "pc_qwen35_4b_gpu_v4.json"),
    ("Qwen3 2507 Q4", "qwen3_2507_holdout_v4_60.json", "pc_qwen3_instruct2507_gpu_v4.json"),
    ("Gemma 4 E2B Q4", "gemma4_holdout_v4_60.json", "pc_gemma4_e2b_gpu_v4.json"),
    ("Ministral 3B Q4", "ministral3_3b_holdout_v4_60.json", "pc_ministral3_3b_gpu_v4.json"),
]


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))["results"] if path.exists() else []


def parse(row):
    try:
        return json.loads(row.get("raw") or "")
    except (ValueError, TypeError):
        return None


def mean(rows):
    numbers = [r["seconds"] for r in rows if isinstance(r.get("seconds"), (int, float))]
    return statistics.mean(numbers) if numbers else 0


def main():
    lines = [
        "# Согласованность A55 CPU и Windows RTX 2060 CUDA",
        "",
        "Только сохранённые синтетические v4 ответы; никакого нового инференса. "
        "Сопоставляются строго одинаковые ID, рубрика, Q4 GGUF, контекст2048 и max192. "
        "Частично пройденные серии **не** равнозначны полной выборке.",
        "",
        "| Модель | n пар (из 60) | Одинаковая категория | Разные автор/target | A55 HTTP mean / RTX HTTP mean | Примеры расхождений |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for model, afile, pfile in MODELS:
        phone = [r for r in load(A55 / afile) if not r.get("error")]
        win = {r["id"]: r for r in load(RTX / pfile) if not r.get("error")}
        pairs = [(r, win[r["id"]]) for r in phone if r["id"] in win]
        if not pairs:
            lines.append(f"| {model} | 0 | — | — | — | Нет данных |")
            continue
        same = attr_diff = 0
        notes = []
        for ar, pr in pairs:
            a, p = parse(ar), parse(pr)
            if not isinstance(a, dict) or not isinstance(p, dict):
                notes.append(ar["id"] + ": ошибка JSON")
                continue
            same += a.get("category") == p.get("category")
            attr_diff += (a.get("author") != p.get("author") or
                          a.get("target_message_id") != p.get("target_message_id"))
            if a.get("category") != p.get("category"):
                notes.append(f"{ar['id']}: {a.get('category')} vs {p.get('category')}")
        note = "; ".join(notes[:2]) if notes else "все категории совпали"
        lines.append(
            f"| {model} | {len(pairs)} | {same}/{len(pairs)} | {attr_diff}/{len(pairs)} | "
            f"{mean([a for a, _ in pairs]):.1f} с / {mean([p for _, p in pairs]):.2f} с | {note} |"
        )
    lines += [
        "",
        "Одинаковая категория не гарантирует её правильность. Устройства могут различаться "
        "по округлению/модельной реализации даже при temperature=0. HTTP mean включает "
        "первое обращение, не заменяет throughput llama-bench. "
        "Отсутствующие A55 ID не включены, метрики для n<60 нельзя ранжировать на равных с 60/60.",
    ]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(OUT)


if __name__ == "__main__":
    main()
