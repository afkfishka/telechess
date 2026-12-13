"""Build the self-contained Windows exDesktop .plugin artifact."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
import zipfile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DIST = HERE / "dist"
RUNTIME_FILES = {
    "telegram-integration/shared/brilliant_embedded_controller.py": ROOT / "telegram-integration/shared/controller.py",
    "product/brilliant_local_engine.py": ROOT / "product/local_engine.py",
    "product/brilliant_app_core.py": ROOT / "product/app_core.py",
}
PLACEHOLDER = "_RUNTIME_SOURCE = {}"


def build() -> Path:
    runtime_sources = {}
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for archive_name, source_path in RUNTIME_FILES.items():
            if not source_path.is_file():
                raise FileNotFoundError(f"Required runtime module is missing: {source_path}")
            content = source_path.read_text(encoding="utf-8")
            if archive_name.endswith("brilliant_embedded_controller.py"):
                content = content.replace(
                    "from local_engine import _http_json, analyze_local",
                    "from brilliant_local_engine import _http_json, analyze_local",
                )
            elif archive_name.endswith("brilliant_local_engine.py"):
                content = content.replace(
                    "from .app_core import selected_context",
                    "from brilliant_app_core import selected_context",
                ).replace(
                    "from app_core import selected_context",
                    "from brilliant_app_core import selected_context",
                )
            runtime_sources[archive_name] = content
            archive.writestr(archive_name, content.encode("utf-8"))
    bundle = buffer.getvalue()

    source = (HERE / "brilliant_plugin.py").read_text(encoding="utf-8")
    if source.count(PLACEHOLDER) != 1:
        raise RuntimeError("Canonical plugin must contain exactly one empty runtime bundle placeholder")
    release = source.replace(PLACEHOLDER, f"_RUNTIME_SOURCE = {runtime_sources!r}", 1)

    DIST.mkdir(parents=True, exist_ok=True)
    plugin_path = DIST / "brilliant_telegram_windows.plugin"
    temp_path = plugin_path.with_suffix(plugin_path.suffix + ".tmp")
    temp_path.write_text(release, encoding="utf-8", newline="\n")
    temp_path.replace(plugin_path)
    return plugin_path


if __name__ == "__main__":
    result = build()
    print(f"Built {result}")
    print(f"Size: {result.stat().st_size} bytes")
