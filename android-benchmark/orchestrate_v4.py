"""Run paired synthetic-dialog research sequentially on an ADB-connected Android phone.

No Telegram content is accessed. Results/logs are saved on Windows. The runtime,
weights, shell inference process, and ADB forward are removed from the device
in a finally block. Must be used only when the phone is connected over USB.

Usage (from project root):
  python -u android-benchmark/orchestrate_v4.py --models qwen35_4b,gemma4,qwen3_2507

The paired selection is frozen in study_selection_v4.json. Resume a model only
with the same corpus digest and settings. Do not edit the dataset or rubric.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
LOCAL = "/data/local/tmp/briilliant_v4"
PORT = 18080
SERVERPORT = 9931
REGISTRY = {
    "qwen35_4b": ROOT / "models" / "Qwen_Qwen3.5-4B-Q4_K_M.gguf",
    "gemma4": ROOT / "models" / "google_gemma-4-E2B-it-Q4_K_M.gguf",
    "qwen3_2507": PROJECT / "pc-benchmark" / "models" / "Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
    "qwen35_2b": ROOT / "models" / "Qwen3.5-2B-Q4_K_M.gguf",
    "ministral3_3b": ROOT / "models" / "mistralai_Ministral-3-3B-Instruct-2512-Q4_K_M.gguf",
}


def command(args, *, timeout=None, silent=False):
    proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout)
    if proc.returncode and not silent:
        raise RuntimeError(f"Command {args[:2]} failed: {proc.returncode} {proc.stderr[-600:]}")
    return proc.stdout.strip()


def safe_adb(*args, silent=False):
    return command(["adb", "shell", *args], timeout=30, silent=silent)


def kill_server():
    pids = safe_adb("pidof", "llama-server", silent=True).split()
    for pid in pids:
        if pid.isdigit():
            cmdline = safe_adb("cat", f"/proc/{pid}/cmdline", silent=True)
            if LOCAL in cmdline:
                safe_adb("kill", "-TERM", pid, silent=True)
    time.sleep(1)


def health():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=3) as response:
            return json.load(response).get("status") == "ok"
    except (OSError, ValueError):
        return False


def stats():
    b = safe_adb("dumpsys", "battery")
    t = next((line.strip().split(":", 1)[1].strip() for line in b.splitlines()
              if line.strip().startswith("temperature:")), None)
    charge = next((line.strip().split(":", 1)[1].strip() for line in b.splitlines()
                   if line.strip().startswith("level:")), None)
    mem = safe_adb("cat", "/proc/meminfo")
    avail = next((line.split()[1] for line in mem.splitlines() if line.startswith("MemAvailable:")), None)
    return {"battery_c": float(t) / 10 if t else None, "battery_level": int(charge) if charge else None,
            "available_kb": int(avail) if avail else None}


def run_one(key, case_ids, args):
    file = REGISTRY[key]
    if not file.exists() or file.stat().st_size < 500_000_000:
        raise FileNotFoundError(f"Model not ready: {file}")
    remote = LOCAL + "/models/" + file.name
    label = f"{key}_{args.label_tag}_{len(case_ids)}"
    artifact_key = key if args.label_tag == "holdout_v4" else f"{key}_{args.label_tag}"
    output = ROOT / "results" / (label + ".json")
    logpath = ROOT / "results" / (f"{artifact_key}_server_v4.log")
    recordpath = ROOT / "results" / (f"{artifact_key}_load_v4.json")
    if output.exists() and not args.resume:
        raise FileExistsError(f"{output} already exists. Use --resume.")
    # Never overwrite server logs or cold-start telemetry from an earlier run.
    if args.resume and logpath.exists():
        part = 2
        while (ROOT / "results" / f"{artifact_key}_server_v4_part{part}.log").exists():
            part += 1
        logpath = ROOT / "results" / f"{artifact_key}_server_v4_part{part}.log"
        recordpath = ROOT / "results" / f"{artifact_key}_load_v4_part{part}.json"
    kill_server()
    print(f"[TRANSFER] {key} {file.stat().st_size} bytes", flush=True)
    time0 = time.perf_counter()
    command(["adb", "push", str(file), remote], timeout=420)
    transfer_s = round(time.perf_counter() - time0, 3)
    script = (f"LD_LIBRARY_PATH={LOCAL}/runtime {LOCAL}/runtime/llama-server"
              f" -m {remote} -c {args.context} -t 4 -tb 4 -np 1"
              f" --reasoning off --host 127.0.0.1 --port {SERVERPORT} --no-webui")
    result = {"model": key, "file": str(file), "bytes": file.stat().st_size,
              "transfer_seconds": transfer_s, "run": script, "started_at_utc": datetime.now(timezone.utc).isoformat(),
              "before": stats()}
    server = None
    telemetry = None
    try:
        with logpath.open("w", encoding="utf-8") as slog:
            started = time.perf_counter()
            server = subprocess.Popen(["adb", "shell", script], stdout=slog, stderr=subprocess.STDOUT)
            while time.perf_counter() - started < 180:
                if server.poll() is not None:
                    raise RuntimeError(f"llama-server exited {server.returncode}: {logpath}")
                if health():
                    break
                time.sleep(1)
            else:
                raise TimeoutError("model cold load exceeded 180s")
            result["cold_load_seconds"] = round(time.perf_counter() - started, 3)
            result["after_load"] = stats()
            recordpath.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"[READY] {key} cold_load={result['cold_load_seconds']}s RAM {result['after_load']}", flush=True)
            telemetry = subprocess.Popen([
                sys.executable, str(ROOT / "telemetry_v4.py"), "--label", artifact_key + "_v4",
                "--interval", "12", "--limit", "2000"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            run = [sys.executable, str(ROOT / "holdout_eval.py"), "--label", label,
                   "--schema", "--max-tokens", "192", "--context-tokens", str(args.context),
                   "--ids", ",".join(case_ids), "--cases", str(ROOT / args.cases_file),
                   "--timeout", "240"]
            if args.limit:
                run.extend(["--limit", str(args.limit)])
            if output.exists():
                run.append("--resume")
            started_eval = time.perf_counter()
            worker = subprocess.Popen(run, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                      text=True, encoding="utf-8", errors="replace", bufsize=1)
            try:
                recent_lines = []
                for line in worker.stdout:
                    recent_lines.append(line.rstrip())
                    recent_lines = recent_lines[-20:]
                    progress = bool(re.match(rf"\s*\d+/{len(case_ids)}\s", line))
                    if line.strip() and (progress or "Saved:" in line or "Traceback" in line
                                         or "Error" in line or "Exception" in line):
                        print(f"[{key}] {line.rstrip()}", flush=True)
                    info = stats() if progress else None
                    if info and ((info["available_kb"] is not None and info["available_kb"] < 650_000)
                                 or (info["battery_c"] is not None and info["battery_c"] > 43)
                                 or (info["battery_level"] is not None and info["battery_level"] < 20)):
                        print(f"[SAFETY_STOP] {info}", flush=True)
                        worker.terminate()
                        break
                worker.wait(timeout=15)
            finally:
                if worker.poll() is None:
                    worker.kill()
                    worker.wait()
            result["run_seconds"] = round(time.perf_counter() - started_eval, 3)
            result["exit_code"] = worker.returncode
            result["after"] = stats()
            recordpath.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
            if worker.returncode:
                raise RuntimeError(f"{key} benchmark exited {worker.returncode}; output tail: {recent_lines[-8:]}")
    finally:
        if telemetry and telemetry.poll() is None:
            telemetry.terminate()
            try:
                telemetry.wait(timeout=5)
            except subprocess.TimeoutExpired:
                telemetry.kill()
                telemetry.wait()
        kill_server()
        if server and server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()
        safe_adb("rm", "-f", remote, silent=True)
        print(f"[CLEANED] {key}", flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--models", default="qwen35_4b,gemma4,qwen3_2507")
    p.add_argument("--context", type=int, default=2048)
    p.add_argument("--resume", action="store_true")
    p.add_argument("--limit", type=int, default=0,
                   help="Run only first N of frozen selection, for bounded resumable sessions")
    p.add_argument("--ids-file", default="study_selection_v4.json",
                   help="Frozen selection JSON under android-benchmark; by default original 60")
    p.add_argument("--cases-file", default="holdout_v4.json",
                   help="Dataset under android-benchmark; must match frozen selection digest")
    p.add_argument("--label-tag", default="holdout_v4",
                   help="Unique safe experiment tag; default retains original comparable names")
    args = p.parse_args()
    assert Path(args.ids_file).name == args.ids_file, "Selection must be in android-benchmark"
    assert Path(args.cases_file).name == args.cases_file, "Dataset must be in android-benchmark"
    assert re.fullmatch(r"[A-Za-z0-9._-]+", args.label_tag), "Unsafe label-tag"
    assert 2048 <= args.context <= 8192, "Context not in documented range"
    selection = json.loads((ROOT / args.ids_file).read_text(encoding="utf-8"))
    assert 1 <= selection["count"] <= 100 and selection["count"] == len(selection["ids"])
    assert selection["corpus_sha256"] == __import__("hashlib").sha256((ROOT / args.cases_file).read_bytes()).hexdigest()
    names = [name.strip() for name in args.models.split(",") if name.strip()]
    assert names and all(name in REGISTRY for name in names)
    assert 0 <= args.limit <= len(selection["ids"])
    command(["adb", "forward", f"tcp:{PORT}", f"tcp:{SERVERPORT}"], timeout=20)
    try:
        safe_adb("mkdir", "-p", LOCAL + "/models")
        runtime = ROOT / "engine" / "runtime"
        if not (runtime / "llama-server").is_file():
            raise FileNotFoundError(f"Android runtime missing on PC: {runtime}")
        print("[RUNTIME] installing verified local ARM64 llama.cpp files", flush=True)
        command(["adb", "push", str(runtime), LOCAL + "/"], timeout=360)
        safe_adb("chmod", "755", LOCAL + "/runtime/llama-server")
        for key in names:
            run_one(key, selection["ids"], args)
    finally:
        kill_server()
        command(["adb", "forward", "--remove", f"tcp:{PORT}"], timeout=20, silent=True)
        safe_adb("rm", "-rf", LOCAL, silent=True)


if __name__ == "__main__":
    main()
