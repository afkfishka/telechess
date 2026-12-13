"""Evaluate a preregistered conservative UI policy on already generated v4 predictions.

Policy never reads gold to decide what to show. The gold is used solely AFTER
the policy to score event detection and false rare badges. No learning or
automatic threshold tuning takes place. For new UI implementation the rule
must be revalidated on independent dialogs before enabling automatic badges.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).parent
EVENTS = {"brilliant", "great", "best", "excellent", "inaccuracy", "mistake", "miss", "blunder"}
RARE = {"brilliant", "blunder"}


def decision(case, row, mode="safe"):
    try:
        pred = json.loads(row.get("raw", ""))
    except (TypeError, ValueError):
        return (False, "invalid_json")
    if not isinstance(pred, dict) or set(pred) != {"target_message_id", "author", "category", "evidence_ids", "explanation"}:
        return (False, "invalid_schema")
    if pred.get("target_message_id") != case["target_message_id"] or pred.get("author") != case["target_author"]:
        return (False, "incorrect_target_or_author")
    if pred.get("category") not in EVENTS:
        return (False, "routine_or_none")
    evidence = pred.get("evidence_ids")
    msgids = {m["id"] for m in case["messages"]} - {case["target_message_id"]}
    if (not isinstance(evidence, list) or not evidence or len(evidence) > 3 or
            any(type(i) is not int or i not in msgids for i in evidence)):
        return (False, "missing_or_invalid_evidence")
    if not isinstance(pred.get("explanation"), str) or not pred["explanation"].strip():
        return (False, "missing_explanation")
    if mode == "safe" and pred["category"] in RARE:
        # Rare automatic claims require a second, independent validation pass.
        # This experiment did not perform that pass, so suppress them.
        return (False, "rare_requires_second_review")
    return (True, "shown")


def analyze(raw, mode):
    sample = json.loads((ROOT / "holdout_v4.json").read_text(encoding="utf-8"))
    by_id = {c["id"]: c for c in sample}
    selection = set(json.loads((ROOT / "study_selection_v4.json").read_text(encoding="utf-8"))["ids"])
    rows = [r for r in raw if r.get("id") in selection]
    counts = Counter()
    tp = fp = fn = tn = 0
    false_rare_shown = 0
    evidence_checked = 0
    for row in rows:
        case = by_id[row["id"]]
        display, reason = decision(case, row, mode)
        counts[reason] += 1
        gold_event = bool(case["is_interesting"])
        if display and gold_event: tp += 1
        elif display and not gold_event: fp += 1
        elif not display and gold_event: fn += 1
        else: tn += 1
        try:
            pred = json.loads(row.get("raw", ""))
        except (ValueError, TypeError):
            pred = {}
        if display and isinstance(pred, dict) and pred.get("category") in RARE and pred["category"] not in case["gold"]["acceptable"]:
            false_rare_shown += 1
        if display and isinstance(pred, dict): evidence_checked += len(pred.get("evidence_ids", []))
    return {"n": len(rows), "mode": mode, "displayed": tp+fp,
            "tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "precision": round(tp/(tp+fp),4) if tp+fp else None,
            "recall": round(tp/(tp+fn),4) if tp+fn else None,
            "event_f1": round(2*tp/(2*tp+fp+fn),4) if 2*tp+fp+fn else None,
            "false_rare_shown": false_rare_shown,
            "evidence_references_to_review": evidence_checked,
            "decision_counts": dict(counts)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("results", nargs="+", type=Path)
    args = parser.parse_args()
    for path in args.results:
        data = json.loads(path.read_text(encoding="utf-8"))
        rows = data.get("results") or data.get("cases") or []
        print(json.dumps({"file": str(path), "manual_syntax_and_ids_only": analyze(rows, "manual"),
                          "safe_auto_policy": analyze(rows, "safe")}, ensure_ascii=False, indent=2))
