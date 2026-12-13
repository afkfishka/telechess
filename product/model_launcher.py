"""User-triggered, local-only llama.cpp server lifecycle.

Reuses already downloaded GGUF and benchmark engine files. Never downloads,
changes models or starts any server automatically. Closes only its own process.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import threading

from local_engine import _loopback_endpoint, _http_json, healthcheck


ROOT = Path(os.environ.get("BRILLIANT_PROJECT_ROOT") or Path(__file__).resolve().parents[1])
CUDA_EXE = ROOT / "pc-benchmark" / "engine" / "cuda" / "llama-server.exe"
CPU_EXE = ROOT / "pc-benchmark" / "engine" / "cpu" / "llama-server.exe"
FOUR_B = ROOT / "android-benchmark" / "models" / "Qwen_Qwen3.5-4B-Q4_K_M.gguf"
TWO_B = ROOT / "android-benchmark" / "models" / "Qwen3.5-2B-Q4_K_M.gguf"
LOCAL_ALIAS = "brilliant-qwen35-local"
_LOCK = threading.Lock()
_PROCESS = None


def local_model_id(endpoint: str) -> str:
    """List the model actually served on a strict localhost IP endpoint."""
    result = _http_json(endpoint, "/v1/models", timeout=3.0)
    models = result.get("data", []) if isinstance(result, dict) else []
    if not isinstance(models, list):
        raise RuntimeError("Локальный сервер вернул непонятный список моделей")
    ids = [row.get("id") for row in models if isinstance(row, dict)
           and isinstance(row.get("id"), str) and 0 < len(row["id"]) <= 200]
    if not ids:
        raise RuntimeError("На локальном сервере нет загруженной модели")
    return ids[0]


def _free_cuda_memory_mib() -> int:
    try:
        p = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=4, check=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return int(p.stdout.strip().splitlines()[0].strip())
    except (OSError, ValueError, subprocess.SubprocessError, IndexError):
        return 0


def start_local_model(*, endpoint: str = "http://127.0.0.1:8080", variant: str = "4B") -> str:
    """Starts a bounded local server only after the user presses Start in GUI."""
    global _PROCESS
    host, port, _ = _loopback_endpoint(endpoint)
    if host != "127.0.0.1":
        raise ValueError("Встроенный запуск доступен только на 127.0.0.1")
    if healthcheck(endpoint):
        return "Локальная модель уже запущена на выбранном порту"
    with _LOCK:
        if _PROCESS is not None and _PROCESS.poll() is None:
            return "Модель уже загружается. Проверь готовность через несколько секунд."
        if variant not in {"4B", "2B"}:
            raise ValueError("Неизвестный вариант локальной модели")
        free = _free_cuda_memory_mib()
        gpu = CUDA_EXE.exists() and free >= (4500 if variant == "4B" else 2500)
        exe = CUDA_EXE if gpu else CPU_EXE
        model = FOUR_B if variant == "4B" else TWO_B
        if not model.is_file() or not exe.is_file():
            raise RuntimeError("Локальная GGUF или llama-server.exe не найдены в проекте. Загрузка из сети отключена.")
        if model.stat().st_size < 500_000_000:
            raise RuntimeError("Файл модели выглядит неполным. Запуск запрещён.")
        # Disable llama-server logs, so no user text or prompt can leak to disk.
        cmd = [str(exe), "-m", str(model), "--host", host, "--port", str(port),
               "-c", "4096", "-t", "6", "-tb", "6", "-np", "1",
               "-ngl", "99" if gpu else "0", "-a", LOCAL_ALIAS, "--reasoning", "off",
               "--no-webui", "--log-disable"]
        _PROCESS = subprocess.Popen(cmd, cwd=exe.parent, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return ("Запущена локальная модель " + variant + (" на CUDA" if gpu else " на CPU") +
                ". Подожди загрузку; сервер доступен только через 127.0.0.1.")


def stop_local_model() -> bool:
    """Never kill an unrelated llama-server process."""
    global _PROCESS
    with _LOCK:
        if _PROCESS is None:
            return False
        process = _PROCESS
        _PROCESS = None
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        return True
