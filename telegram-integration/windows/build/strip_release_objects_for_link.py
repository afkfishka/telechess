"""Preserve unstripped Release COFF objects and link stripped copies, F: only.

This operation is intentionally separate from CMake and is reversible. It
never modifies C++ sources, Qt, dependency libraries, or the user's files.
Run only while all native compilers/linkers are stopped.
"""

from __future__ import annotations

import argparse
import csv
import os
from pathlib import Path
import subprocess
import sys


OUT = Path(r"F:\BrilliantBuildRelocation\telegram_out")
BACKUP = Path(r"F:\BrilliantBuildRelocation\telegram_obj_unstripped_backup_20261212")
MANIFEST = Path(r"E:\BrilliantBuildCache\telegram_obj_strip_20261212.csv")
OBJCOPY = Path(
    r"E:\ThirdParty\rust\rustup\toolchains\1.96.1-x86_64-pc-windows-msvc"
    r"\lib\rustlib\x86_64-pc-windows-msvc\bin\rust-objcopy.exe"
)
PROBE = Path(
    r"Telegram\CMakeFiles\Telegram.dir\Release\SourceFiles\history"
    r"\view\history_view_message.cpp.obj"
)
MIN_SIZE = 5 * 1024 * 1024


def check_roots() -> None:
    if not OUT.is_dir() or not OBJCOPY.is_file():
        raise RuntimeError("Known native build directory or objcopy missing")
    for path in (OUT, BACKUP, MANIFEST.parent):
        if not path.resolve().is_relative_to(Path(path.anchor).resolve()):
            raise RuntimeError(f"Invalid root {path}")
    if OUT.resolve() != OUT:
        raise RuntimeError("The direct F: native build directory is a redirect")
    if BACKUP.exists() and BACKUP.is_symlink():
        raise RuntimeError("Backup is a symlink")
    if (OUT / "Telegram" / "CMakeFiles" / "Telegram.dir" / "Release").is_dir() is False:
        raise RuntimeError("Expected Telegram Release tree missing")


def candidates(probe: bool) -> list[Path]:
    if probe:
        return [OUT / PROBE]
    found = []
    for path in OUT.rglob("*.obj"):
        if "Release" not in path.relative_to(OUT).parts:
            continue
        if path.stat().st_size >= MIN_SIZE:
            found.append(path)
    found.sort(key=lambda p: p.stat().st_size, reverse=True)
    return found


def do_one(path: Path, writer: csv.writer) -> tuple[int, int]:
    relative = path.relative_to(OUT)
    backup = BACKUP / relative
    if backup.exists():
        if not path.exists():
            raise RuntimeError(f"Missing link object after prior backup: {relative}")
        # A previous invocation already stripped this object.
        return (0, 0)
    if not path.is_file() or path.is_symlink():
        raise RuntimeError(f"Invalid source object: {path}")
    original_size = path.stat().st_size
    backup.parent.mkdir(parents=True, exist_ok=True)
    # Atomic rename on the same F: volume, never delete an unstripped object.
    path.replace(backup)
    try:
        result = subprocess.run(
            [str(OBJCOPY), "--strip-debug", str(backup), str(path)],
            capture_output=True, text=True, timeout=120,
        )
        if result.returncode or not path.is_file() or path.stat().st_size < 128:
            raise RuntimeError(f"objcopy rc={result.returncode}: {result.stderr[:500]}")
        compact_size = path.stat().st_size
        if compact_size > original_size:
            raise RuntimeError("Debug stripping increased the file size")
    except Exception:
        path.unlink(missing_ok=True)
        backup.replace(path)
        raise
    writer.writerow([str(relative), original_size, compact_size])
    return original_size, compact_size


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--probe", action="store_true", help="One known object")
    args = parser.parse_args()
    check_roots()
    BACKUP.mkdir(parents=True, exist_ok=True)
    entries = candidates(args.probe)
    print(f"CANDIDATES={len(entries)}", flush=True)
    if not entries:
        return 0
    first = not MANIFEST.exists()
    count = 0
    original = compact = 0
    with MANIFEST.open("a", encoding="utf-8", newline="") as manifest:
        writer = csv.writer(manifest)
        if first:
            writer.writerow(["relative_path", "original_bytes", "stripped_bytes"])
        for path in entries:
            old, new = do_one(path, writer)
            if old:
                count += 1
                original += old
                compact += new
                if count % 25 == 0 or count == len(entries):
                    manifest.flush()
                    print(
                        f"STRIPPED={count} ORIGINAL_GIB={original/2**30:.2f} "
                        f"COMPACT_GIB={compact/2**30:.2f} SAVED_GIB={(original-compact)/2**30:.2f}",
                        flush=True,
                    )
    print(f"FINISHED={count} MANIFEST={MANIFEST}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
