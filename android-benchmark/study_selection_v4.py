"""Frozen 60-case stratified paired comparison from the independently authored 100-case holdout.

Keep the original dataset and its annotations untouched; choose a deterministic
subset by GOLD DISTRIBUTION, without using any model predictions. The first
50 were already queued on Galaxy A55; retain them, add all rare brilliant
cases and six underrepresented-class cases. The extension was defined after
the first few responses existed; this does not make the 60-case subset fully
prospective, but no selection depends on prediction correctness. Never put
labels in an LLM request.
"""

import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).parent
CORPUS = ROOT / "holdout_v4.json"
OUTPUT = ROOT / "study_selection_v4.json"


def build():
    raw = CORPUS.read_bytes()
    cases = json.loads(raw.decode("utf-8-sig"))
    picked = list(cases[:50])
    seen = {case["id"] for case in picked}
    priorities = {"brilliant": 4, "excellent": 2, "best": 2, "book": 2}
    for label, amount in priorities.items():
        eligible = [case for case in cases[50:] if case["gold"]["category"] == label]
        if len(eligible) < amount:
            raise ValueError(f"Not enough unseen {label} examples")
        for case in eligible[:amount]:
            if case["id"] not in seen:
                seen.add(case["id"])
                picked.append(case)
    ordered = [case for case in cases if case["id"] in seen]
    assert len(ordered) == 60
    counts = dict(Counter(case["gold"]["category"] for case in ordered))
    assert len(counts) == 11 and counts["brilliant"] == 4
    result = {"corpus_sha256": hashlib.sha256(raw).hexdigest(),
              "selection_rule": "first50 plus all4 brilliant + next2 excellent + next2 best + next2 book",
              "count": len(ordered), "ids": [c["id"] for c in ordered], "gold_distribution": counts,
              "long": sum(len(c["messages"]) >= 20 for c in ordered),
              "group": sum("group" in c["tags"] for c in ordered)}
    if OUTPUT.exists():
        stored = json.loads(OUTPUT.read_text(encoding="utf-8"))
        assert stored == result, "Frozen selection unexpectedly changed"
    else:
        OUTPUT.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items() if key != "ids"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    build()
