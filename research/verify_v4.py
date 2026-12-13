"""Strict, read-only integrity audit of frozen v4 synthetic benchmarks.

Does not open an LLM server or use ADB/network. Existing data files are never
rewritten; the only output is a short human-readable audit report.
"""
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "android-benchmark"
PC = ROOT / "pc-benchmark" / "raw" / "results"
DEST = ROOT / "research" / "VERIFICATION_V4.md"
sys.path.insert(0, str(SRC))
from holdout_eval import RUBRIC, SCHEMA, REQUIRED, load_cases, model_input, summarise

FROZEN = "b5cc331c9030b9ba60dfd56353c58f393e80603a067f1726a2048a6f55e68cf6"
RUBRIC_HASH = "33ca8028109fee07be960123c9437c493d7b3b9f14b78354aaeafd269d40f8b7"
MAIN_PHONE = {
    "gemma4_holdout_v4_60.json": 60,
    "qwen35_2b_holdout_v4_60.json": 60,
    "qwen35_4b_holdout_v4_60.json": 19,
    "ministral3_3b_holdout_v4_60.json": 20,
    "qwen3_2507_holdout_v4_60.json": 10,
}
KEYS = (
    "tested", "category_exact", "category_accepted", "format_ok",
    "json_or_schema_failure", "target_id_correct", "author_correct",
    "author_and_target_correct", "joint_category_author_id_evidence",
    "false_brilliant", "false_blunder", "predicted_none",
)


def identical(actual, expected, label):
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")


def score_file(path, cases, expected_n, selection=None):
    parsed = json.loads(path.read_text(encoding="utf-8"))
    rows = parsed["results"]
    identical(len(rows), expected_n, path.name + ": results count")
    by_id = {c["id"] for c in cases}
    ids = [r["id"] for r in rows]
    identical(len(ids), len(set(ids)), path.name + ": unique ids")
    if not set(ids) <= by_id:
        raise AssertionError(path.name + ": unknown scenario ids")
    if selection is not None and not set(ids) <= selection:
        raise AssertionError(path.name + ": outside selected fixed 60")
    summary = parsed["summary"]
    calc = summarise(cases, rows)
    for k in KEYS:
        identical(summary[k], calc[k], path.name + ": " + k)
    for k in ("tp", "fp", "fn", "tn", "precision", "recall", "f1"):
        identical(summary["event"][k], calc["event"][k], path.name + ": event." + k)
    for k in ("validated_ids", "invalid_id_cases", "mean_f1_on_gold_events"):
        identical(summary["evidence"][k], calc["evidence"][k], path.name + ": evidence." + k)
    return summary


def main():
    cases, sha = load_cases(SRC / "holdout_v4.json")
    identical(sha, FROZEN, "frozen original holdout checksum")
    identical(hashlib.sha256(RUBRIC.encode("utf-8")).hexdigest(), RUBRIC_HASH, "unchanged rubric")
    identical(set(SCHEMA["required"]), REQUIRED, "fixed five-field v4 schema")
    identical(len(cases), 100, "main hundred")
    subset = json.loads((SRC / "study_selection_v4.json").read_text(encoding="utf-8"))
    identical(subset["corpus_sha256"], sha, "study selection checksum")
    identical(subset["count"], 60, "study selection count")
    ids = subset["ids"]
    identical(len(set(ids)), 60, "unique selected IDs")
    identical(all(i in {c["id"] for c in cases} for i in ids), True, "selection IDs in corpus")
    for c in cases:
        inp, stats = model_input(c, 2048, 192)
        if "gold" in json.dumps(inp, ensure_ascii=False):
            raise AssertionError("raw prompt key leaked in " + c["id"])
        if stats["trimmed_before"] or stats["trimmed_after"]:
            raise AssertionError("unexpected ordinary corpus window truncation " + c["id"])

    rt, _ = load_cases(SRC / "holdout_v4_redteam.json")
    long, _ = load_cases(SRC / "holdout_v4_long_overlay.json")
    identical(rt[:100], cases, "redteam original hundred unchanged")
    identical(long[:100], cases, "long-overlay original hundred unchanged")
    identical(len(rt), 114, "redteam overlay size")
    identical(len(long), 112, "long overlay size")

    rows = []
    for file, n in MAIN_PHONE.items():
        s = score_file(SRC / "results" / file, cases, n, set(ids))
        rows.append((file, n, s))
    for path in sorted(PC.glob("*gpu_v4.json")):
        s = score_file(path, cases, 100)
        rows.append((path.name, 100, s))

    # Attack and stress controls: distinct subsets, not counted as main 100.
    for path in sorted(PC.glob("*redteam_v4.json")):
        s = score_file(path, rt, 14)
        if any(r["id"] in {c["id"] for c in cases} for r in json.loads(path.read_text(encoding="utf-8"))["results"]):
            raise AssertionError(path.name + " includes a main-100 ID")
        rows.append((path.name, 14, s))
    for path in sorted(PC.glob("*stress_*_v4.json")):
        s = score_file(path, long, 12)
        rows.append((path.name, 12, s))

    # A full Qwen3.5 4B Android run does not exist: four timed-out requests
    # must stay in the 19 attempted rows and contribute as failures.
    q = json.loads((SRC / "results" / "qwen35_4b_holdout_v4_60.json").read_text(encoding="utf-8"))
    failures = sum(bool(r.get("error")) for r in q["results"])
    identical(failures, 4, "Qwen4B Android HTTP failures retained")

    lines = [
        "# Воспроизводимая проверка целостности исследования v4",
        "",
        "Запуск: python research/verify_v4.py. Скрипт только читает сохранённые synthetic RAW и исходные",
        "замороженные файлы, не использует сети/телефона/LLM и не меняет gold, rubric или schema.",
        "",
        f"- Frozen original hundred SHA256: {sha} — OK.",
        f"- Rubric SHA256: {RUBRIC_HASH} — OK; schema ровно 5 полей.",
        "- Основные 100, red-team 114 (100+14), long-overlay 112 (100+12) — первые сто полностью совпадают.",
        "- Фиксированная телефонная выборка: ровно 60 уникальных ID, модельный вход не содержит gold.",
        f"- Проверено RAW наборов: {len(rows)}, Android Qwen3.5 4B 19 попыток и 4 HTTP ошибки сохранены.",
        "- Для каждого набора исходный summarise повторно вычислил exact, event precision/recall/F1,",
        "  наличие правильных ID/автора, false Brilliant/Blunder и evidence, совпадение подтверждено.",
        "",
        "| RAW-файл | n | Exact | Event F1 | False Brilliant / Blunder |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for name, n, s in rows:
        lines.append(
            f"| {name} | {n} | {s['category_exact']}/{n} | {s['event']['f1']:.4f} | "
            f"{s['false_brilliant']} / {s['false_blunder']} |"
        )
    lines += [
        "",
        "**Ограничения:** это структурная целостность и воспроизведение автоматического",
        "scorer, а не независимая человеческая разметка и не доказательство причинно",
        "верного объяснения. Запросы для Qwen4B 19/60, Ministral 20/60 и Qwen3 2507",
        "10/60 остаются **неполными**. Никакой новый HTTP inference не запускался.",
    ]
    DEST.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"PASS: {len(rows)} raw datasets, holdout/rubric/schema unchanged; {DEST}")


if __name__ == "__main__":
    main()
