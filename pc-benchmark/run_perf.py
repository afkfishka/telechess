"""Run fixed llama-bench pp/tg tests, preserving raw output and GPU memory samples."""

import argparse
import json
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MODELS = {
    "2b": ROOT / "android-benchmark/models/Qwen3.5-2B-Q4_K_M.gguf",
    "4b": ROOT / "android-benchmark/models/Qwen_Qwen3.5-4B-Q4_K_M.gguf",
    "instruct2507": ROOT / "pc-benchmark/models/Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
}


def gpu_status():
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.free,utilization.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=7, check=True,
        )
        used, free, utilization = [int(x.strip()) for x in out.stdout.splitlines()[0].split(",")]
        return {"used_mib": used, "free_mib": free, "utilization_percent": utilization}
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def run_one(bench, key, backend, repeat, threads, gpu_layers, timeout, min_free_mib):
    model = MODELS[key]
    if not model.is_file():
        raise FileNotFoundError(model)
    layers = gpu_layers if backend == "gpu" else 0
    cmd = [str(bench), "-m", str(model), "-p", "128", "-n", "32", "-r", str(repeat),
           "-t", str(threads), "-ngl", str(layers), "-o", "json"]
    out_dir = Path(__file__).resolve().parent / "raw"
    out_dir.mkdir(exist_ok=True)
    stem = f"perf_{key}_{backend}"
    initial = gpu_status()
    samples = []
    started = time.perf_counter()
    reason = None
    with (out_dir / f"{stem}.stdout.txt").open("w", encoding="utf-8") as stdout, \
            (out_dir / f"{stem}.stderr.txt").open("w", encoding="utf-8") as stderr:
        process = subprocess.Popen(cmd, stdout=stdout, stderr=stderr)
        try:
            while process.poll() is None:
                sample = gpu_status()
                if sample:
                    sample["elapsed_seconds"] = round(time.perf_counter() - started, 2)
                    samples.append(sample)
                    if backend == "gpu" and sample["free_mib"] < min_free_mib:
                        reason = f"stopped: free GPU memory below {min_free_mib} MiB"
                        process.terminate()
                        break
                if time.perf_counter() - started > timeout:
                    reason = f"stopped: exceeded {timeout} seconds"
                    process.terminate()
                    break
                time.sleep(1)
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)
    elapsed = round(time.perf_counter() - started, 2)
    output = (out_dir / f"{stem}.stdout.txt").read_text(encoding="utf-8", errors="replace")
    error = (out_dir / f"{stem}.stderr.txt").read_text(encoding="utf-8", errors="replace")
    result = {"datetime_utc": datetime.now(timezone.utc).isoformat(), "model": str(model),
              "backend": backend, "command": cmd, "exit_code": process.returncode,
              "elapsed_seconds": elapsed, "stopped_reason": reason,
              "gpu_before": initial, "gpu_peak_used_mib": max((s["used_mib"] for s in samples), default=None),
              "gpu_min_free_mib": min((s["free_mib"] for s in samples), default=None),
              "gpu_samples": samples, "stdout": output, "stderr": error}
    (out_dir / f"{stem}.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"{stem}: code={process.returncode} total={elapsed}s peak_vram={result['gpu_peak_used_mib']} MiB", flush=True)
    if process.returncode or reason:
        print(f"{reason or error[-500:]}", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bench", type=Path, required=True)
    parser.add_argument("--models", default="2b,4b,instruct2507")
    parser.add_argument("--backends", default="cpu,gpu")
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--threads", type=int, default=6)
    parser.add_argument("--gpu-layers", type=int, default=99)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--min-free-mib", type=int, default=384)
    args = parser.parse_args()
    for key in args.models.split(","):
        if key not in MODELS:
            parser.error(f"unknown model {key}")
        for backend in args.backends.split(","):
            if backend not in {"cpu", "gpu"}:
                parser.error(f"unknown backend {backend}")
            run_one(args.bench, key, backend, args.repeat, args.threads,
                    args.gpu_layers, args.timeout, args.min_free_mib)


if __name__ == "__main__":
    main()
