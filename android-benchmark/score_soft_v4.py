"""Post-hoc descriptive coarse/near-label scores using preregistered SCORING.md.

No inference and no effect on existing raw scores. Read the original frozen
gold, give category exact score 1, adjacent 0.5, all others 0. This permits
robust comparison without claiming independent human labels.
"""

import argparse
import json
import statistics
from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent
ADJACENT = {
    "none": (), "book": ("good",), "good": ("book",),
    "excellent": ("great", "best"), "great": ("excellent", "best"),
    "best": ("great", "excellent"), "brilliant": (),
    "inaccuracy": ("mistake",), "mistake": ("inaccuracy", "blunder"),
    "blunder": ("mistake",), "miss": ("inaccuracy",),
}


def get_raw_category(row):
    try:
        pred = json.loads(row.get("raw", ""))
        return pred.get("category") if isinstance(pred, dict) else None
    except (ValueError, TypeError):
        return None


def score(path):
    study = json.loads((HERE / "study_selection_v4.json").read_text(encoding="utf-8"))
    allcases = {x["id"]: x for x in json.loads((HERE / "holdout_v4.json").read_text(encoding="utf-8"))}
    data = json.loads(path.read_text(encoding="utf-8"))
    raw = data.get("results") or data.get("cases") or []
    rows = [r for r in raw if r.get("id") in study["ids"]]
    if not rows:
        raise ValueError(f"No main-study cases in {path}")
    rows2 = []
    for row in rows:
        gold = allcases[row["id"]]["gold"]["category"]
        pred = get_raw_category(row)
        val = 1.0 if pred == gold else (0.5 if pred in ADJACENT[gold] else 0.0)
        rows2.append((row["id"], gold, pred, val))
    by_label = {}
    for category in ADJACENT:
        eligible = [r for r in rows2 if r[1] == category]
        if eligible:
            by_label[category] = {"n": len(eligible), "strict": sum(r[3] == 1 for r in eligible),
                                  "near_average": round(statistics.mean(r[3] for r in eligible), 3)}
    return {"file": str(path), "n": len(rows2), "strict_accuracy": round(sum(x[3] == 1 for x in rows2)/len(rows2), 4),
            "adjacent_partial_score": round(statistics.mean(x[3] for x in rows2), 4),
            "macro_adjacent_score": round(statistics.mean(x["near_average"] for x in by_label.values()), 4),
            "by_gold": by_label,
            "false_brilliant": [x[0] for x in rows2 if x[2] == "brilliant" and x[1] != "brilliant"],
            "false_blunder": [x[0] for x in rows2 if x[2] == "blunder" and x[1] != "blunder"]}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("results", nargs="+", type=Path)
    a = p.parse_args()
    for file in a.results:
        print(json.dumps(score(file), ensure_ascii=False, indent=2))
