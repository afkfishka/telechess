"""Summarize saved Android telemetry and llama.cpp timings from real phone tests.

No device connection or inference is required; safe to rerun after cleanup.
Time series statistics are observational. For thermal throttling conclusions,
repeat at controlled ambient conditions and compare matched token lengths.
"""

import json
import math
import re
import statistics
from pathlib import Path

HERE = Path(__file__).parent
RESULTS = HERE / "results"


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def q(values, p):
    xs = sorted(values)
    return xs[max(0, math.ceil(len(xs)*p)-1)] if xs else None


def summaries(values):
    xs = [x for x in values if isinstance(x, (int, float))]
    return {"n": len(xs), "min": round(min(xs), 3) if xs else None,
            "max": round(max(xs), 3) if xs else None,
            "mean": round(statistics.mean(xs), 3) if xs else None,
            "p50": round(statistics.median(xs), 3) if xs else None,
            "p90": round(q(xs, .9), 3) if xs else None}


def parse_timing(logpath):
    if not logpath.exists():
        return []
    timings = []
    for line in logpath.read_text(encoding="utf-8", errors="replace").splitlines():
        if "I slot print_timing:" not in line:
            continue
        if "prompt eval time =" in line:
            typ = "prefill"
        elif " eval time =" in line:
            typ = "generation"
        else:
            continue
        match = re.search(r"eval time =\s*([\d.]+) ms\s*/\s*(\d+) tokens.*?,\s*([\d.]+) tokens per second", line)
        if not match:
            continue
        timings.append({"type": typ, "ms": float(match.group(1)),
                        "tokens": int(match.group(2)), "tokens_s": float(match.group(3))})
    return timings


def inspect(model):
    base = RESULTS / (model + "_holdout_v4_60.json")
    if model == "qwen35_2b":
        base = RESULTS / "qwen35_2b_holdout_v4_60.json"
    raw = load_json(base)
    tele = RESULTS / (model + "_v4_telemetry.jsonl")
    if model == "qwen35_2b":
        tele = RESULTS / "qwen35_2b_v4_telemetry.jsonl"
    series = []
    if tele.exists():
        for line in tele.read_text(encoding="utf-8").splitlines():
            try:
                entry = json.loads(line)
                if isinstance(entry.get("VmRSS_kB"), int) and entry["VmRSS_kB"] > 0:
                    series.append(entry)
            except json.JSONDecodeError:
                pass
    logs = sorted(RESULTS.glob(model + "_server_v4*.log"))
    perf = [x for path in logs for x in parse_timing(path)]
    gen = [r["tokens_s"] for r in perf if r["type"] == "generation"]
    pre = [r["tokens_s"] for r in perf if r["type"] == "prefill"]
    n = len(gen)
    stage = max(1, n//3)
    summary = {
        "model": model, "results_file": str(base), "telemetry_file": str(tele),
        "samples": len(series), "completed": len(raw.get("results", [])) if raw else 0,
        "rss_peak_MiB": round(max((e.get("VmRSS_kB") or 0) for e in series)/1024, 1) if series else None,
        "hwm_peak_MiB": round(max((e.get("VmHWM_kB") or 0) for e in series)/1024, 1) if series else None,
        "swap_peak_MiB": round(max((e.get("VmSwap_kB") or 0) for e in series)/1024, 1) if series else None,
        "mem_available_min_MiB": round(min((e.get("MemAvailable_kB") or 999999999) for e in series)/1024, 1) if series else None,
        "battery_temperature_C": summaries([e.get("temperature_c") for e in series]),
        "battery_level_first_last": [series[0].get("battery_percent"), series[-1].get("battery_percent")] if series else None,
        "decode_tokens_s": summaries(gen),
        "prefill_tokens_s": summaries(pre),
        "decode_first_third_tps": summaries(gen[:stage]),
        "decode_last_third_tps": summaries(gen[-stage:]),
        "latency_s": summaries([r.get("seconds") for r in (raw.get("results", []) if raw else [])]),
        "cold_load_s": (load_json(RESULTS / (model + "_load_v4.json")) or {}).get("cold_load_seconds"),
        "server_log_segments": [p.name for p in logs],
        "cold_load_sessions_s": [(load_json(p) or {}).get("cold_load_seconds") for p in
                                 sorted(RESULTS.glob(model + "_load_v4*.json"))],
    }
    return summary


if __name__ == "__main__":
    all_results = [inspect(x) for x in ("qwen35_2b", "qwen3_2507", "qwen35_4b", "gemma4", "ministral3_3b")]
    path = RESULTS / "resource_summary_v4.json"
    path.write_text(json.dumps(all_results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for r in all_results:
        print(r["model"], "n=", r["completed"], "RSSmax=", r["hwm_peak_MiB"],
              "swapMax=", r["swap_peak_MiB"], "Tmax=", r["battery_temperature_C"]["max"],
              "decodeTPS=", r["decode_tokens_s"]["mean"],
              "cold=", r["cold_load_s"])
    print("Saved", path)
