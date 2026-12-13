"""Frozen stratified Android quality/latency comparison subset (26 of 100).

This selection retains 10 early Qwen3 2507 cases and selects the remainder
using gold-category counts only; NO model responses are opened or inspected.
It intentionally oversamples the four rare brilliant events and does not
estimate real-world class prevalence. This decision was made after initial
Android runs, so it is an exploratory paired comparison, not a fully blind
pre-registered population sample.
"""

import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).parent
CORPUS = ROOT / "holdout_v4.json"
OUTPUT = ROOT / "study_selection_mobile_v4.json"


def build():
    raw = CORPUS.read_bytes()
    cases = json.loads(raw.decode("utf-8-sig"))
    previous = json.loads((ROOT / "study_selection_v4.json").read_text(encoding="utf-8"))["ids"]
    by_id = {c["id"]: c for c in cases}
    chosen = list(previous[:10])
    seen = set(chosen)
    counts = Counter(by_id[i]["gold"]["category"] for i in chosen)
    targets = {"brilliant": 4, "great": 2, "best": 2, "excellent": 2,
               "good": 2, "book": 2, "inaccuracy": 2, "mistake": 2,
               "miss": 3, "blunder": 2, "none": 3}
    assert sum(targets.values()) == 26
    for label, amount in targets.items():
        eligible = [id for id in previous if by_id[id]["gold"]["category"] == label and id not in seen]
        for id in eligible[:max(0, amount-counts[label])]:
            chosen.append(id)
            seen.add(id)
            counts[label] += 1
    assert len(chosen) == 26 and counts == Counter(targets), (len(chosen), counts)
    assert len(seen) == len(chosen) and all(i in previous for i in chosen)
    manifest = {
        "corpus_sha256": hashlib.sha256(raw).hexdigest(),
        "count": len(chosen), "ids": chosen,
        "selection_rule": "retained initial10; gold-category-only fill to target counts; every class represented",
        "distribution": dict(counts),
        "long_count": sum(len(by_id[i]["messages"]) >= 20 for i in chosen),
        "group_count": sum("group" in by_id[i]["tags"] for i in chosen),
        "scope": "exploratory Android paired test, deliberately enriched rare classes; real class frequencies not inferred",
    }
    if OUTPUT.exists():
        assert json.loads(OUTPUT.read_text(encoding="utf-8")) == manifest, "Frozen selection unexpectedly changed"
    else:
        OUTPUT.write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps({k:v for k,v in manifest.items() if k != "ids"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    build()
