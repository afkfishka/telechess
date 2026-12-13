"""Reproduce the exact local model/engine byte digests without inference.

Read-only input: existing weights and verified binaries. Writes only the
project's research manifest, never alters phone files or downloads anything.
"""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_JSON = ROOT / "research" / "MODEL_MANIFEST_V4.json"
OUT_MD = ROOT / "research" / "MODEL_MANIFEST_V4.md"

WEIGHTS = {
    "android-benchmark/models/google_gemma-4-E2B-it-Q4_K_M.gguf": "v4: RTX100, A55-60",
    "android-benchmark/models/mistralai_Ministral-3-3B-Instruct-2512-Q4_K_M.gguf": "v4: RTX100, A55-partial",
    "android-benchmark/models/Qwen3.5-2B-Q4_K_M.gguf": "v4: RTX100, A55-60",
    "android-benchmark/models/Qwen_Qwen3.5-4B-Q4_K_M.gguf": "v4: RTX100, A55",
    "pc-benchmark/models/Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf": "v4: RTX100, A55-partial",
    "pc-benchmark/models/Qwen_Qwen3.5-4B-Q3_K_M.gguf": "v4: RTX100",
    "pc-benchmark/models/Qwen_Qwen3.5-4B-Q5_K_M.gguf": "v4: RTX100",
    "android-benchmark/models/LFM3-1.7B-Q4_K_M.gguf": "v4: RTX100, base not instruct",
    "android-benchmark/models/Qwen3.5-0.8B-Q4_K_M.gguf": "historical v3 only",
    "android-benchmark/models/LFM2.5-1.2B-Instruct-Q4_K_M.gguf": "historical v3 only",
}
ENGINES = [
    "android-benchmark/engine/runtime/llama-server",
    "pc-benchmark/engine/cuda/llama-server.exe",
    "pc-benchmark/engine/cpu/llama-server.exe",
]


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(4 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    rows = []
    for rel, role in list(WEIGHTS.items()) + [(e, "llama.cpp engine b13146") for e in ENGINES]:
        path = ROOT / rel
        if not path.is_file():
            rows.append({"path": rel, "role": role, "present": False})
            continue
        rows.append({"path": rel, "role": role, "present": True,
                     "size_bytes": path.stat().st_size, "sha256": sha256(path)})
        print(f"[SHA256] {rel} {rows[-1]['sha256'][:16]}…", flush=True)
    output = {"generated": "2026-12-11", "method": "SHA256 actual bytes from existing Windows files; no download or inference",
              "items": rows}
    OUT_JSON.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# Контрольные суммы локальных GGUF и исполняемых файлов",
             "", "Сгенерировано **из реальных байтов на Windows-ПК**, без повторения inference. "
             "Промпты и ответы не изменялись. Обязательные лицензионные условия для распространения "
             "конвертированных GGUF проверяются **отдельно**; SHA256 не является подтверждением лицензии.",
             "", "| Файл | Статус использования | Размер, байт | SHA256 |",
             "| --- | --- | ---: | --- |"]
    for r in rows:
        lines.append(f"| {r['path']} | {r['role']} | {r.get('size_bytes','нет')} | {r.get('sha256','нет файла')} |")
    lines += ["", "После переустановки любого бинарника или изменения GGUF пересчитать этот манифест "
              "перед сравнением с более ранними метриками. "
              "При расходящихся хешах считать модели **разными артефактами**, "
              "даже если в имени совпадают архитектура и квантизация. "
              "Исполняемые бинарники Android CPU и Windows CUDA отличаются; Vulkan/NPU из этих "
              "контрольных сумм не следует."]
    OUT_MD.write_text("\n".join(lines)+"\n", encoding="utf-8")
    print(OUT_JSON, OUT_MD)


if __name__ == "__main__":
    main()
