"""Start the patched exDesktop with an owned local model and isolated test profile.

This trusted launcher runs outside exDesktop's Python plugin sandbox. It never
reads or modifies the user's installed Telegram or its tdata directory.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import http.client
import json
import os
import queue
import re
import secrets
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time


PROJECT_ROOT = Path(__file__).resolve().parents[3]
BUILD_ROOT = Path(r"E:\BrilliantTelegramNativeBuild")
CLIENT_EXE = BUILD_ROOT / "out" / "Release" / "Telegram.exe"
TEST_PROFILE = Path(r"E:\BrilliantTelegramVisualSmoke")
PLUGIN = PROJECT_ROOT / "telegram-integration" / "windows" / "dist" / "brilliant_telegram_windows.plugin"
PLUGIN_ID = "brilliant_telegram_windows"
PROFILE_MARKER_NAME = ".brilliant-owned-isolated-profile-v1"


def _profile_marker_content() -> str:
    # This file marks ONLY the explicitly designated disposable test workdir.
    # It is not a Telegram account, plugin trust flag or security permission.
    return "BRILLIANT_ISOLATED_WORKDIR_V1\n" + str(TEST_PROFILE.resolve()) + "\n"


def _is_redirected_path(path: Path) -> bool:
    # Path.is_junction() arrived in Python 3.12; the trusted launcher must
    # also reject NTFS junctions when invoked through system Python 3.11.
    try:
        if path.is_symlink():
            return True
        junction = getattr(path, "is_junction", None)
        if junction is not None and junction():
            return True
        attributes = getattr(path.lstat(), "st_file_attributes", 0)
        return bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
    except FileNotFoundError:
        return False


def _validate_plugin_artifact(source: Path) -> None:
    tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
    expected = {
        "__id__": PLUGIN_ID,
        "__sdk_version__": "1.4.6.5",
        "__min_version__": "7.5.1.2",
        "__desktop__": True,
        "__desktop_os__": "windows",
        "__permissions__": ["messages.read"],
    }
    values = {}
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id in expected):
            values[node.targets[0].id] = ast.literal_eval(node.value)
    if values != expected:
        raise ValueError("Метаданные .plugin не соответствуют exDesktop 7.5.1.2 и messages.read")
    runtime = next((node for node in tree.body if isinstance(node, ast.Assign)
                    and any(isinstance(target, ast.Name) and target.id == "_RUNTIME_SOURCE"
                            for target in node.targets)), None)
    if runtime is None:
        raise ValueError("В .plugin отсутствует встроенный runtime")
    sources = ast.literal_eval(runtime.value)
    if not isinstance(sources, dict) or set(sources) != {
        "telegram-integration/shared/brilliant_embedded_controller.py",
        "product/brilliant_local_engine.py",
        "product/brilliant_app_core.py",
    } or not all(isinstance(value, str) and value for value in sources.values()):
        raise ValueError("В .plugin повреждён manifest встроенного runtime")


def _validate_isolated_profile() -> None:
    if TEST_PROFILE.exists() and not TEST_PROFILE.is_dir():
        raise ValueError("Каталог тестового профиля занят файлом")
    if _is_redirected_path(TEST_PROFILE):
        raise RuntimeError("Изолированный профиль не должен быть перенаправлением или ссылкой")
    data = TEST_PROFILE / "tdata"
    plugins = data / "plugins"
    sdk_plugins = plugins / "plugins"
    for path in (data, plugins, sdk_plugins):
        if _is_redirected_path(path):
            raise RuntimeError("Изолированный tdata не может ссылаться на другой профиль")
    marker = TEST_PROFILE / PROFILE_MARKER_NAME
    if _is_redirected_path(marker):
        raise RuntimeError("Маркер тестового профиля не должен быть ссылкой")
    if marker.exists():
        if not marker.is_file() or marker.read_text(encoding="utf-8") != _profile_marker_content():
            raise RuntimeError("Неверный маркер принадлежности изолированного профиля")
        return  # A previously launched *owned* profile can be safely restarted.
    if TEST_PROFILE.exists() and any(entry.name != "tdata" for entry in TEST_PROFILE.iterdir()):
        raise RuntimeError("В каталоге изолированного профиля обнаружены посторонние файлы")
    if data.exists() and (not data.is_dir()
                          or any(entry.name != "plugins" for entry in data.iterdir())):
        raise RuntimeError(
            "Тестовый профиль уже содержит Telegram-данные. "
            "Для проверки без аккаунта нужен новый пустой изолированный профиль."
        )


def _run_synthetic_regressions() -> int:
    import unittest

    loader = unittest.TestLoader()
    suites = (loader.discover(str(PROJECT_ROOT / path), pattern="test_*.py",
                              top_level_dir=str(PROJECT_ROOT / path)) for path in (
        "telegram-integration/windows/plugin/tests",
        "telegram-integration/windows/validation",
        "telegram-integration/windows",
        "telegram-integration/shared",
    ))
    result = unittest.TextTestRunner(verbosity=1).run(unittest.TestSuite(suites))
    return 0 if result.wasSuccessful() else 1


def _validate_native_runtime(exe: Path) -> None:
    # A previous full-size EXE remains on disk while LLD links a new native
    # patch. Never mistake it for the freshly fixed binary.
    canonical = PROJECT_ROOT / "telegram-integration" / "windows"
    native_sources = (canonical / "exdesktop-7.5.1.2-native.patch",
                      canonical / "brilliant_shared_controller.h")
    if any(not source.is_file() or source.stat().st_mtime_ns > exe.stat().st_mtime_ns
           for source in native_sources):
        raise RuntimeError("Telegram.exe старее актуального native patch; сначала заверши Release-линковку.")
    with exe.open("rb") as binary:
        header = binary.read(64)
        if len(header) != 64 or header[:2] != b"MZ":
            raise RuntimeError("Telegram.exe не является PE-файлом")
        offset = int.from_bytes(header[60:64], "little")
        if offset < 64 or offset > exe.stat().st_size - 6:
            raise RuntimeError("Повреждён заголовок PE")
        binary.seek(offset)
        if binary.read(6) != b"PE\x00\x00\x64\x86":
            raise RuntimeError("Ожидается Telegram.exe x64")
    runtime = exe.parent / "python"
    for relative in ("python311.dll", "python311.zip", "python311._pth", "_socket.pyd",
                     "vcruntime140.dll", "extera/extera_host.py", "extera/exd_sandbox.py",
                     "extera/base_plugin.py", "extera/_sdk_version.py"):
        path = runtime / relative
        if not path.is_file() or not path.stat().st_size:
            raise FileNotFoundError(f"Не хватает Python SDK runtime: {path}")
    sdk = runtime / "extera" / "_sdk_version.py"
    version = next((ast.literal_eval(node.value) for node in ast.parse(sdk.read_text(encoding="utf-8")).body
                    if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__version__"
                                                          for t in node.targets)), None)
    if version != "1.4.6.5":
        raise RuntimeError("Ожидается Python SDK 1.4.6.5")


def _validate_resources(variant: str) -> tuple[Path, Path, Path]:
    exe = CLIENT_EXE.resolve()
    if (not exe.is_relative_to((BUILD_ROOT / "out").resolve())
            or not exe.is_file() or exe.stat().st_size < 20_000_000):
        raise FileNotFoundError(f"Собранный exDesktop отсутствует: {CLIENT_EXE}")
    _validate_native_runtime(exe)
    if not PLUGIN.is_file() or PLUGIN.stat().st_size < 30000:
        raise FileNotFoundError(f"Не собран установочный .plugin: {PLUGIN}")
    _validate_plugin_artifact(PLUGIN)
    if TEST_PROFILE.resolve().drive.upper() != "E:":
        raise ValueError("Для безопасного тестирования рабочий профиль должен быть на E:.")
    _validate_isolated_profile()

    sys.path.insert(0, str(PROJECT_ROOT / "product"))
    from model_launcher import CUDA_EXE, CPU_EXE, FOUR_B, TWO_B

    model = FOUR_B if variant == "4B" else TWO_B
    if not model.is_file() or model.stat().st_size < 500_000_000:
        raise FileNotFoundError(f"Локальная GGUF не найдена или неполная: {model}")
    if not CUDA_EXE.is_file() and not CPU_EXE.is_file():
        raise FileNotFoundError("Не найден существующий локальный llama-server.exe")
    return exe, model, PLUGIN


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _assert_test_client_stopped(exe: Path) -> None:
    # Inspect process paths only, never Telegram account/session data.
    result = subprocess.run([
        "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
        "Get-Process -Name Telegram -ErrorAction SilentlyContinue | "
        "ForEach-Object { if ($_.Path) { $_.Path } else { '__UNKNOWN__' } }",
    ], capture_output=True, text=True, errors="replace", timeout=15, check=True)
    for line in result.stdout.splitlines():
        path = line.strip()
        if path and (path == "__UNKNOWN__" or Path(path).resolve() == exe.resolve()):
            raise RuntimeError("Закрой только тестовый exDesktop перед запуском или обновлением.")


def _install_into_isolated_profile(source: Path, expected_previous_sha: str | None = None) -> Path:
    _validate_isolated_profile()
    # exDesktop's native DataPath() is cWorkingDir() + 'tdata/plugins/'.
    # The SDK's init() then scans DataPath() + 'plugins', i.e. *nested* here.
    # The outer plugins folder alone is NOT the installable .plugin directory.
    destination = TEST_PROFILE / "tdata" / "plugins" / "plugins" / source.name
    destination.parent.mkdir(parents=True, exist_ok=True)
    if _is_redirected_path(destination):
        raise RuntimeError("Файл плагина в изолированном профиле не должен быть ссылкой")
    if destination.exists():
        old_sha = _sha(destination)
        if old_sha != _sha(source):
            marker = TEST_PROFILE / PROFILE_MARKER_NAME
            if not marker.is_file() or old_sha != expected_previous_sha:
                raise RuntimeError(
                    f"В тестовом профиле уже существует другая версия {source.name}. "
                    "Для подтверждённого обновления укажи --update-plugin-from "
                    f"{old_sha}. Обычный Telegram не затронут."
                )
            backup_dir = TEST_PROFILE / ".brilliant-plugin-backups"
            if _is_redirected_path(backup_dir):
                raise RuntimeError("Каталог резервных копий не должен быть ссылкой")
            backup_dir.mkdir(exist_ok=True)
            backup = backup_dir / (source.name + "." + old_sha + ".bak")
            if _is_redirected_path(backup):
                raise RuntimeError("Резервная копия не должна быть ссылкой")
            if not backup.exists():
                with backup.open("xb") as output:
                    output.write(destination.read_bytes())
            if _sha(backup) != old_sha or _sha(destination) != old_sha:
                raise RuntimeError("Версия плагина изменилась во время обновления")
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(dir=destination.parent, suffix=".tmp", delete=False) as output:
                    temporary = Path(output.name)
                    output.write(source.read_bytes())
                if _sha(temporary) != _sha(source):
                    raise RuntimeError("Ошибка проверки новой версии плагина")
                os.replace(temporary, destination)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
    else:
        shutil.copyfile(source, destination)
    # Create marker only after validating the clean directory and successfully
    # installing the exact plugin. On restart, Telegram's own isolated tdata
    # may now contain a login/profile, which must not be deleted or replaced.
    marker = TEST_PROFILE / PROFILE_MARKER_NAME
    if not marker.exists():
        with marker.open("x", encoding="utf-8") as file:
            file.write(_profile_marker_content())
    return destination


def _start_chatgpt_broker():
    """Start an owned child on an ephemeral loopback port, without OAuth or inference."""
    runtime = PROJECT_ROOT / "cloud-research/windows-siwc/.venv/Scripts/python.exe"
    script = PROJECT_ROOT / "telegram-integration/windows/chatgpt_broker.py"
    if not runtime.is_file() or not script.is_file():
        raise RuntimeError("ChatGPT OAuth runtime is missing; run cloud-research/windows-siwc/setup.cmd first.")
    key = secrets.token_urlsafe(48)
    env = os.environ.copy()
    env["BRILLIANT_CLOUD_KEY"] = key
    env.pop("BRILLIANT_CLOUD_PORT", None)
    proc = subprocess.Popen([str(runtime), "-B", str(script)], cwd=PROJECT_ROOT, env=env,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    ready = queue.Queue(maxsize=1)
    def read_port():
        try:
            ready.put(proc.stdout.readline(32))
        except Exception:
            ready.put(b"")
    threading.Thread(target=read_port, daemon=True).start()
    try:
        line = ready.get(timeout=15)
        port = int(line.strip())
        if not 0 < port <= 65535 or proc.poll() is not None:
            raise RuntimeError("ChatGPT bridge did not start.")
        env["BRILLIANT_CLOUD_PORT"] = str(port)
        proc._brilliant_cloud_endpoint = (port, key)
        return proc, env
    except Exception:
        _stop_chatgpt_broker(proc)
        raise RuntimeError("ChatGPT bridge did not start; no cloud requests enabled.") from None


def _stop_chatgpt_broker(proc):
    if proc is None:
        return
    endpoint = getattr(proc, "_brilliant_cloud_endpoint", None)
    if endpoint and proc.poll() is None:
        try:
            conn = http.client.HTTPConnection("127.0.0.1", endpoint[0], timeout=2)
            try:
                conn.request("POST", "/shutdown", "{}", headers={
                    "Content-Type": "application/json", "Authorization": "Bearer " + endpoint[1],
                    "Connection": "close"})
                conn.getresponse().read(1024)
            finally:
                conn.close()
            proc.wait(timeout=5)
        except Exception:
            pass
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
    if proc.stdout:
        proc.stdout.close()


def _cloud_handoff_path():
    _validate_isolated_profile()
    directory = TEST_PROFILE
    for part in ("tdata", "plugins", "plugins", ".data", PLUGIN_ID):
        directory = directory / part
        if _is_redirected_path(directory):
            raise RuntimeError("Redirected ChatGPT handoff directory")
        directory.mkdir(exist_ok=True)
    path = directory / "cloud-bridge-v1.json"
    if _is_redirected_path(path):
        raise RuntimeError("Redirected ChatGPT handoff file")
    return path


def _write_cloud_handoff(env):
    """Write an ephemeral broker capability, not an OAuth token, to own SDK data."""
    path = _cloud_handoff_path()
    if path.exists():
        if path.stat().st_size > 1024:
            raise RuntimeError("Unknown existing ChatGPT handoff; refusing overwrite")
        existing = json.loads(path.read_text(encoding="utf-8"))
        if set(existing) != {"version", "port", "key"} or existing["version"] != 1:
            raise RuntimeError("Unknown existing ChatGPT handoff; refusing overwrite")
    payload = {"version": 1, "port": int(env["BRILLIANT_CLOUD_PORT"]),
               "key": env["BRILLIANT_CLOUD_KEY"]}
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as file:
            temporary = Path(file.name)
        # Set the ACL before writing a secret to disk. Never emit the user's SID.
        identity = subprocess.check_output(["whoami.exe", "/user", "/fo", "csv", "/nh"])
        sids = re.findall(rb"S-1-[0-9-]+", identity)
        if len(sids) != 1:
            raise RuntimeError("Cannot establish Windows owner of ChatGPT handoff")
        sid = sids[0].decode("ascii")
        acl = subprocess.run(["icacls.exe", str(temporary), "/inheritance:r", "/grant:r",
                              "*" + sid + ":(F)", "*S-1-5-18:(F)"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)
        if acl.returncode != 0:
            raise RuntimeError("Cannot protect ChatGPT handoff file")
        temporary.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(temporary, path)
        return path, payload["key"]
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _clear_cloud_handoff(handoff=None):
    path = _cloud_handoff_path()
    if not path.exists():
        return
    if path.stat().st_size > 1024:
        raise RuntimeError("Unknown ChatGPT handoff; refusing deletion")
    existing = json.loads(path.read_text(encoding="utf-8"))
    if set(existing) != {"version", "port", "key"} or existing["version"] != 1:
        raise RuntimeError("Unknown ChatGPT handoff; refusing deletion")
    if handoff is None or (path == handoff[0] and existing["key"] == handoff[1]):
        path.unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description="БРИИИЛИАНТ внутри Windows exDesktop, без доступа к обычному Telegram")
    parser.add_argument("--variant", choices=("4B", "2B"), default="4B")
    parser.add_argument("--chatgpt", action="store_true", help="Enable the official OAuth bridge; cloud remains off until explicitly consented.")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true", help="Только проверить файлы, ничего не запускать")
    modes.add_argument("--synthetic", action="store_true", help="Офлайн-тесты без Telegram, модели и профиля")
    modes.add_argument("--install-only", action="store_true", help="Установить пакет в тестовый профиль, не запускать клиент")
    parser.add_argument("--update-plugin-from", metavar="SHA256", help="Явно заменить известную предыдущую версию в принадлежащем проекту профиле")
    args = parser.parse_args()
    if args.update_plugin_from is not None:
        args.update_plugin_from = args.update_plugin_from.lower()
        if (args.check or args.synthetic or len(args.update_plugin_from) != 64
                or any(c not in "0123456789abcdef" for c in args.update_plugin_from)):
            parser.error("--update-plugin-from требует точный SHA256 и режим установки/запуска")
    if args.synthetic:
        return _run_synthetic_regressions()
    try:
        exe, model, plugin = _validate_resources(args.variant)
        print(f"Telegram: {exe}\nПлагин: {plugin}\nЛокальная GGUF: {model}\nТестовый профиль: {TEST_PROFILE}")
        if args.check:
            print("Проверка файлов пройдена; загрузка плагина в exDesktop не проверялась.")
            print("SDK по умолчанию блокирует неподтверждённый .plugin как UNKNOWN_SOURCE. ")
            print("Доверие к этому файлу и разрешение messages.read нужно подтвердить в менеджере плагинов тестового клиента.")
            return 0

        # This is deliberately separate from the user's existing Telegram profile.
        _assert_test_client_stopped(exe)
        installed_plugin = _install_into_isolated_profile(plugin, args.update_plugin_from)
        print(f"Файл скопирован только в изолированный профиль: {installed_plugin}")
        print("Для активации потребуется явное доверие к плагину через менеджер exDesktop; "
              "автоматического разрешения UNKNOWN_SOURCE и messages.read нет.")
        if args.install_only:
            return 0
        from model_launcher import start_local_model, stop_local_model
        from local_engine import healthcheck

        broker = None
        handoff = None
        try:
            # A local-only launch must not accept a capability left by a crash.
            _clear_cloud_handoff()
            print(start_local_model(endpoint="http://127.0.0.1:8080", variant=args.variant))
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                if healthcheck("http://127.0.0.1:8080"):
                    break
                time.sleep(2)
            else:
                raise RuntimeError("Локальная модель не стала доступной на 127.0.0.1:8080")

            print("Локальная модель готова. Запускаю Telegram с отдельным tdata; вход не выполняется автоматически.")
            env = os.environ.copy()
            # Never inherit stale bridge credentials from another launcher.
            env.pop("BRILLIANT_CLOUD_PORT", None)
            env.pop("BRILLIANT_CLOUD_KEY", None)
            if args.chatgpt:
                broker, broker_env = _start_chatgpt_broker()
                handoff = _write_cloud_handoff(broker_env)
                print("ChatGPT OAuth bridge ready (cloud analysis remains off).")
            # Keep the exact, locally patched exDesktop 7.5.1.2 binary intact:
            # this flag is supported by core/launcher.cpp and disables updates.
            client = subprocess.Popen([str(exe), "-workdir", str(TEST_PROFILE), "-noupdate"], cwd=exe.parent, env=env)
            return client.wait()
        finally:
            try:
                if handoff is not None:
                    _clear_cloud_handoff(handoff)
            finally:
                try:
                    _stop_chatgpt_broker(broker)
                finally:
                    stop_local_model()  # Stops only this Python process's owned llama-server.
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"Остановка без входа в аккаунт: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
