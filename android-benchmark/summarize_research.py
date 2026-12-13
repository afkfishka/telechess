"""Summarize measured quality and latency; doesn't infer semantic accuracy of explanations."""

import json
import math
import statistics
from pathlib import Path


HERE = Path(__file__).parent
CASES = json.loads((HERE / "research_cases.json").read_text(encoding="utf-8"))
BY_ID = {case["id"]: case for case in CASES}
BASELINE = sum("none" in case["accepted"] for case in CASES)
print(f"always-none baseline: {BASELINE}/{len(CASES)}")
print("name | match | valid-json | false-brilliant | important-missed | median sec | p90 sec")
paths = sorted({* (HERE / "results").glob("*_holdout_v3.json"),
                * (HERE / "results").glob("*_schema_v3.json")})
for path in paths:
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data.get("cases", [])
    if not rows:
        continue
    times = sorted(r["seconds"] for r in rows)
    false_brilliant = sum(r.get("category") == "brilliant" and "brilliant" not in BY_ID[r["id"]]["accepted"] for r in rows)
    missed = sum(r.get("category") == "none" and BY_ID[r["id"]]["kind"] == "important" for r in rows)
    print(f"{path.stem} | {sum(r.get('accepted', False) for r in rows)}/{len(rows)} | "
          f"{sum(r.get('format_ok', False) for r in rows)}/{len(rows)} | {false_brilliant} | {missed} | "
          f"{statistics.median(times):.2f} | {times[math.ceil(0.9*len(times))-1]:.2f}")
