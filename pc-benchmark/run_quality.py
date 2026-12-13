"""Launch Windows llama.cpp and reuse the exact Android v4 holdout protocol/scorer."""

import argparse
import json
import subprocess
import sys
import time
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace


HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent / "android-benchmark"))
import holdout_eval  # noqa: E402


def gpu_status():
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.free,utilization.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=8, check=True,
        )
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def launch_server(args, logfile):
    layers = args.gpu_layers if args.backend == "gpu" else 0
    cmd = [str(args.server.resolve()), "-m", str(args.model.resolve()),
           "-c", str(args.context_tokens), "-t", str(args.threads),
           "-tb", str(args.threads), "-ngl", str(layers), "--host", "127.0.0.1",
           "--port", str(args.port), "-np", "1", "--reasoning", "off"]
    started = time.perf_counter()
    process = subprocess.Popen(cmd, stdout=logfile, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{args.port}"
    try:
        while time.perf_counter() - started < args.startup_timeout:
            if process.poll() is not None:
                raise RuntimeError(f"llama-server exited {process.returncode}; see server log")
            try:
                if holdout_eval.request_json(url + "/health", timeout=2).get("status") == "ok":
                    return process, cmd, url, round(time.perf_counter() - started, 3)
            except (urllib.error.URLError, TimeoutError, ValueError):
                pass
            time.sleep(0.5)
        raise TimeoutError("llama-server startup timeout; see server log")
    except Exception:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--cases", type=Path, default=HERE.parent / "android-benchmark/holdout_v4.json")
    parser.add_argument("--backend", choices=("cpu", "gpu"), required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--threads", type=int, default=6)
    parser.add_argument("--gpu-layers", type=int, default=99)
    parser.add_argument("--context-tokens", type=int, default=2048)
    parser.add_argument("--max-tokens", type=int, default=192)
    parser.add_argument("--startup-timeout", type=int, default=180)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--port", type=int, default=18081)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--ids", default="", help="Exact comma-separated holdout IDs, as supported by holdout_eval.py")
    parser.add_argument("--tag", default="", help="Select a v4 tag, as supported by holdout_eval.py")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    if not args.server.is_file() or not args.model.is_file():
        parser.error("--server and --model must point to existing files")
    cases, checksum = holdout_eval.load_cases(args.cases)
    holdout_eval.HERE = HERE / "raw"  # scores go only into pc-benchmark/raw/results
    raw = HERE / "raw"
    raw.mkdir(exist_ok=True)
    metadata_file = raw / f"{args.label}.startup.json"
    log_path = raw / f"{args.label}.server.log"
    metadata = {"datetime_utc": datetime.now(timezone.utc).isoformat(),
                "dataset_sha256": checksum, "backend": args.backend,
                "hardware": "i5-11400F 6C/12T; NVIDIA RTX 2060 6GB",
                "model": str(args.model.resolve()), "gpu_before": gpu_status()}
    process = None
    try:
        with log_path.open("w", encoding="utf-8") as logfile:
            process, command, url, startup = launch_server(args, logfile)
            metadata.update({"server_command": command, "startup_seconds": startup,
                             "gpu_after_load": gpu_status(),
                             "v4_rubric_sha256": __import__("hashlib").sha256(holdout_eval.RUBRIC.encode()).hexdigest()})
            metadata_file.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
            request_args = SimpleNamespace(
                label=args.label, cases=str(args.cases.resolve()), url=url,
                schema=True, max_tokens=args.max_tokens, context_tokens=args.context_tokens,
                temperature=0.0, timeout=args.timeout, limit=args.limit,
                ids=args.ids, tag=args.tag, resume=args.resume,
            )
            holdout_eval.run(request_args, cases, checksum)
    finally:
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
        metadata["gpu_after_shutdown"] = gpu_status()
        metadata["server_log"] = str(log_path)
        metadata_file.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
