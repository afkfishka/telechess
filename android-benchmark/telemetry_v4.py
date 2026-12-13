"""Passive Android memory/temperature sampler for synthetic local LLM tests.

Run concurrently with llama-server; writes one JSONL record every interval.
Does not read Telegram, contacts, logs, or other application data.
"""

import argparse
import json
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path


def adb(*args, timeout=9):
    result = subprocess.run(["adb", "shell", *args], capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return result.stdout.strip()


def number(text, key):
    found = re.search(rf"(?m)^\s*{re.escape(key)}:\s*(\d+)", text)
    return int(found.group(1)) if found else None


def snapshot(label):
    pid = adb("pidof", "llama-server")
    pid = next((p for p in pid.split() if p.isdigit()), None)
    proc = adb("cat", f"/proc/{pid}/status") if pid else ""
    mem = adb("cat", "/proc/meminfo")
    battery = adb("dumpsys", "battery")
    return {
        "time_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": label,
        "pid": pid,
        "VmRSS_kB": number(proc, "VmRSS"),
        "VmHWM_kB": number(proc, "VmHWM"),
        "VmSwap_kB": number(proc, "VmSwap"),
        "MemAvailable_kB": number(mem, "MemAvailable"),
        "temperature_c": (number(battery, "temperature") or 0) / 10,
        "battery_percent": number(battery, "level"),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True)
    parser.add_argument("--interval", type=float, default=10)
    parser.add_argument("--limit", type=int, default=2000)
    args = parser.parse_args()
    out = Path(__file__).parent / "results" / (args.label + "_telemetry.jsonl")
    out.parent.mkdir(exist_ok=True)
    # A resumed benchmark must retain measurements from earlier sessions.
    with out.open("a", encoding="utf-8") as f:
        for i in range(args.limit):
            try:
                row = snapshot(args.label)
            except Exception as exc:
                row = {"error": str(exc), "sample": i}
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            if i % 12 == 0:
                print(json.dumps({"sample": i, **row}, ensure_ascii=False), flush=True)
            time.sleep(args.interval)
