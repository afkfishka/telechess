"""exDesktop 7.5.1.2 adapter for the shared embedded review controller.

This plugin requires the companion native patch: Python plugin hooks alone do
not expose per-bubble painting or an account-safe native badge registry.
"""

__id__ = "brilliant_telegram_windows"
__name__ = "БРИИИЛИАНТ"
__version__ = "0.3.2-poc"
__description__ = "Шахматные оценки сообщений: Qwen или ChatGPT с отдельным согласием."
__author__ = "БРИИИЛИАНТ"
__app_version__ = "7.5.1.2"
__min_version__ = "7.5.1.2"
__sdk_version__ = "1.4.6.5"
__desktop__ = True
__desktop_os__ = "windows"
__permissions__ = ["messages.read"]

# Populated by build_plugin.py with plain UTF-8 Python source for the installable artifact.
_RUNTIME_SOURCE = {}

from pathlib import Path
import os
import sys
import threading
import time
import json
import http.client
import hmac
import secrets

from base_plugin import BasePlugin, MenuItemData, MenuItemType

# UI labels only: the frozen model categories and v4 JSON remain unchanged.
BADGE_LABELS = {
    "brilliant": "Блестящий ход", "great": "Отличный ход", "best": "Лучший ход",
    "excellent": "Превосходный ход", "good": "Хороший ход", "book": "Теория",
    "inaccuracy": "Неточность", "mistake": "Ошибка", "miss": "Упущенная возможность",
    "blunder": "Зевок",
}

def _find_project_root():
    if _RUNTIME_SOURCE:
        # A release must use its own SDK-managed files, never silently fall
        # back to an old development checkout if an update cannot be installed.
        import file_utils
        data_dir = file_utils.get_plugin_dir(__id__)
        if not data_dir:
            raise RuntimeError("SDK plugin data directory unavailable")
        runtime = Path(data_dir) / "runtime"
        if not _bundle_matches(runtime):
            _install_runtime_bundle(runtime)
            for name in ("brilliant_embedded_controller", "brilliant_local_engine", "brilliant_app_core"):
                loaded = sys.modules.get(name)
                if getattr(loaded, "__file__", None):
                    sys.modules.pop(name, None)
        if not _bundle_matches(runtime):
            raise RuntimeError("Embedded runtime verification failed")
        return runtime.resolve()
    candidates = []
    try:
        import file_utils
        data_dir = file_utils.get_plugin_dir(__id__)
        if data_dir:
            runtime = Path(data_dir) / "runtime"
            candidates.append(runtime)
    except Exception:
        pass
    configured = os.environ.get("BRILLIANT_PROJECT_ROOT")
    if configured:
        candidates.append(Path(configured))
    candidates.append(Path(__file__).resolve().parents[2])
    for candidate in candidates:
        if _has_runtime(candidate):
            return candidate.resolve()
    raise RuntimeError("Не найден локальный runtime БРИИИЛИАНТА в папке данных плагина.")


def _bundle_matches(root):
    try:
        return all((root / name).read_text(encoding="utf-8") == content
                   for name, content in _RUNTIME_SOURCE.items())
    except (OSError, UnicodeError):
        return False


def _has_runtime(root):
    shared = root / "telegram-integration" / "shared"
    product = root / "product"
    packaged = (shared / "brilliant_embedded_controller.py").is_file()
    packaged = packaged and (product / "brilliant_local_engine.py").is_file()
    packaged = packaged and (product / "brilliant_app_core.py").is_file()
    development = (shared / "controller.py").is_file()
    development = development and (product / "local_engine.py").is_file()
    development = development and (product / "app_core.py").is_file()
    return packaged or development


def _install_runtime_bundle(destination):
    destination.mkdir(parents=True, exist_ok=True)
    expected = {
        "telegram-integration/shared/brilliant_embedded_controller.py",
        "product/brilliant_local_engine.py",
        "product/brilliant_app_core.py",
    }
    if set(_RUNTIME_SOURCE) != expected:
        raise RuntimeError("Invalid embedded runtime manifest")
    for name in sorted(expected):
        content = _RUNTIME_SOURCE[name]
        if not isinstance(content, str) or not content or len(content) > 512_000:
            raise RuntimeError("Invalid embedded runtime source")
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        # A same-size update within one filesystem timestamp tick must not
        # accidentally import bytecode from the previous release.
        for cached in (target.parent / "__pycache__").glob(target.stem + ".*.pyc"):
            cached.unlink(missing_ok=True)
        temporary = target.with_suffix(target.suffix + ".tmp")
        temporary.write_text(content, encoding="utf-8")
        os.replace(temporary, target)
    if not _has_runtime(destination):
        raise RuntimeError("Embedded runtime installation is incomplete")


ROOT = _find_project_root()
SHARED = ROOT / "telegram-integration" / "shared"
if str(SHARED) not in sys.path:
    sys.path.append(str(SHARED))
try:
    from brilliant_embedded_controller import EmbeddedController, Message, local_backend
except ImportError:
    # Development checkout uses the canonical shared controller filename.
    from controller import EmbeddedController, Message, local_backend


class CloudClient:
    """Authenticated launcher-owned loopback bridge; no OAuth credentials here."""
    def __init__(self):
        self.port = 0
        self.key = ""
        try:
            # Embedded CPython is isolated; launch environment variables are not
            # a reliable channel. Only our SDK-owned plugin data directory is used.
            import file_utils
            directory = file_utils.get_plugin_dir(__id__)
            if directory:
                file = Path(directory) / "cloud-bridge-v1.json"
                if file.is_file() and file.stat().st_size <= 1024:
                    config = json.loads(file.read_text(encoding="utf-8"))
                    if (set(config) == {"version", "port", "key"} and config["version"] == 1
                            and type(config["port"]) is int and isinstance(config["key"], str)):
                        self.port, self.key = config["port"], config["key"]
        except Exception:
            pass
        self.available = 0 < self.port <= 65535 and 40 <= len(self.key) <= 100

    def rpc(self, command, data=None, cancel=None):
        if not self.available:
            raise RuntimeError("cloud_bridge_unavailable")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=4)
        try:
            # Verify ownership before sending a bearer or any conversation data,
            # and never reconnect to another listener after the challenge.
            nonce = secrets.token_urlsafe(24)
            conn.request("POST", "/hello", body=json.dumps({"nonce": nonce}), headers={
                "Content-Type": "application/json"})
            sock = conn.sock
            hello = conn.getresponse()
            proof = json.loads(hello.read(1025))
            expected = hmac.new(self.key.encode(), ("hello:" + nonce).encode(), "sha256").hexdigest()
            if (hello.status != 200 or not isinstance(proof, dict)
                    or not isinstance(proof.get("proof"), str)
                    or not hmac.compare_digest(expected, proof["proof"])
                    or sock is None or conn.sock is not sock):
                raise RuntimeError("unverified_cloud_bridge")
            conn.auto_open = 0
            if cancel is not None and cancel.is_set():
                raise RuntimeError("cancelled")
            body = json.dumps(data or {}, ensure_ascii=False).encode("utf-8")
            conn.request("POST", "/" + command, body=body, headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + self.key,
                "Connection": "close",
            })
            response = conn.getresponse()
            raw = response.read(128001)
            if response.status != 200 or len(raw) > 128000:
                raise RuntimeError("cloud_bridge_error")
            answer = json.loads(raw)
            if not isinstance(answer, dict) or answer.get("ok") is False:
                raise RuntimeError("cloud_request_failed")
            return answer
        finally:
            conn.close()

    def job(self, command, data, cancel, timeout=200):
        if cancel.is_set():
            raise RuntimeError("cancelled")
        # A caller-known ID lets cancellation reach the broker even before
        # the initial HTTP reply/job registration arrives.
        job = secrets.token_urlsafe(24)
        stop = threading.Event()
        def watch_cancel():
            while not stop.wait(0.05):
                if cancel.is_set():
                    try:
                        self.rpc("cancel", {"job": job})
                    except Exception:
                        pass
                    return
        threading.Thread(target=watch_cancel, daemon=True).start()
        done = False
        deadline = time.monotonic() + timeout
        try:
            answer = self.rpc(command, {**data, "job_id": job}, cancel=cancel)
            if answer.get("job") != job:
                raise RuntimeError("cloud_bridge_error")
            while not cancel.wait(0.25) and time.monotonic() < deadline:
                answer = self.rpc("poll", {"job": job})
                if answer.get("done") is True:
                    done = True
                    if answer.get("ok") is not True:
                        raise RuntimeError("cloud_request_failed")
                    return answer
            raise RuntimeError("cloud_cancelled_or_timeout")
        finally:
            stop.set()
            if not done:
                try:
                    self.rpc("cancel", {"job": job})
                except Exception:
                    pass

    def backend(self, grant):
        stopped = threading.Event()
        def infer(context, target, cancel):
            if stopped.is_set() or cancel.is_set():
                raise RuntimeError("cloud_stopped")
            try:
                return self.job("infer", {"grant": grant, "messages": context,
                                          "target": target}, cancel)["answer"]
            except Exception:
                if not cancel.is_set():
                    stopped.set()
                raise
        return infer


class BrilliantPlugin(BasePlugin):
    def on_plugin_load(self):
        _require_native_patch()
        self._unloading = False
        self._error_lock = threading.Lock()
        self._local_error_notified = False
        # Cloud consent is never restored, including after Update.
        self._provider = "local"
        self._cloud = CloudClient()
        self._cloud_lifetime = threading.Event()
        self._cloud_busy = False
        self._cloud_catalog = []
        self._cloud_model = None
        self._cloud_grant = None
        self._cloud_epoch = 0
        self._cloud_halted = False
        self._publish_stats = {"shown": 0, "cleared": 0, "bridge_errors": 0}
        self._menu_registered = False
        self._controller = EmbeddedController(
            local_infer=local_backend("http://127.0.0.1:8080"),
            repaint=self._repaint_native,
            reuse_completed=True,
        )
        self._history_runs = {}
        self._diagnostic = None
        self._modes = {}
        self._restore_local_modes()
        self._register_menus()

    def _restore_local_modes(self):
        # v1 stored transient account indices; they are not safe to map to
        # stable native session IDs. Only explicitly opted-in v2 keys are restored.
        for value in self.get_setting("chat_modes_v2", []):
            try:
                account, peer, mode = str(value).split(":", 2)
                if mode in ("moments", "all"):
                    key = (account, peer)
                    self._modes[key] = mode
                    self._controller.set_mode(account, peer, mode)
                    _native_call("set_brilliant_chat_enabled", int(account), int(peer), True)
            except (TypeError, ValueError):
                continue

    def _register_menus(self):
        if self._menu_registered:
            for item_id in ("brilliant.toggle_chat_mode", "brilliant.review_selected_message",
                            "brilliant.review_loaded_history"):
                self.remove_menu_item(item_id)
        cloud = self._provider == "chatgpt"
        self.add_menu_item(MenuItemData(
            MenuItemType.CHAT_ACTION_MENU,
            ("БРИИИЛИАНТ: ChatGPT — разрешить / моменты / все / выкл." if cloud else
             "БРИИИЛИАНТ: режим этого чата (выкл. / моменты / все)"),
            self._toggle_chat,
            item_id="brilliant.toggle_chat_mode",
        ))
        self.add_menu_item(MenuItemData(
            MenuItemType.MESSAGE_CONTEXT_MENU,
            ("Оценить выбранное сообщение через ChatGPT" if cloud else
             "Оценить выбранное сообщение локально"),
            self._review_selected_message,
            item_id="brilliant.review_selected_message",
        ))
        self.add_menu_item(MenuItemData(
            MenuItemType.CHAT_ACTION_MENU,
            ("Оценить до 8 загруженных сообщений через ChatGPT" if cloud else
             "Оценить загруженную историю чата локально"),
            self._review_loaded_history,
            item_id="brilliant.review_loaded_history",
        ))
        self._menu_registered = True

    def _revoke_grant(self, grant):
        if not grant:
            return
        def revoke():
            try:
                self._cloud.rpc("disarm", {"grant": grant})
            except Exception:
                pass
        threading.Thread(target=revoke, daemon=True).start()

    def _release_cloud_grant(self):
        grant = self._cloud_grant
        self._cloud_grant = None
        self._revoke_grant(grant)

    def _switch_provider(self, provider, grant=None):
        # Cancel prior work and clear native opt-ins/badges before changing provider.
        if self._unloading or (provider == "chatgpt" and not grant):
            self._revoke_grant(grant)
            return
        self._cloud_epoch += 1
        self._cloud_halted = False
        self._history_runs.clear()
        self._controller.close()
        cleared = _native_call("clear_brilliant_badges")
        self._release_cloud_grant()
        if cleared is not True:
            self._revoke_grant(grant)
            self._provider = "local"
            self._modes = {}
            self._controller = EmbeddedController(local_infer=local_backend("http://127.0.0.1:8080"),
                                                  repaint=self._repaint_native, reuse_completed=True)
            self._register_menus()
            _native_call("toast", "Не удалось очистить native-разрешения. Анализ выключен; перезапусти клиент.")
            return
        self._provider = provider
        self._modes = {}
        self._local_error_notified = False
        self._cloud_grant = grant
        backend = (self._cloud.backend(grant) if provider == "chatgpt" else
                   local_backend("http://127.0.0.1:8080"))
        self._controller = EmbeddedController(local_infer=backend, repaint=self._repaint_native,
                                              cooldown=30 if provider == "chatgpt" else 10,
                                              reuse_completed=True)
        if provider == "local":
            self._restore_local_modes()
        self._register_menus()
        _native_call("toast", ("БРИИИЛИАНТ: ChatGPT выбран. Каждый чат выключен; разреши облачный анализ отдельно."
                              if provider == "chatgpt" else "БРИИИЛИАНТ: локальная Qwen выбрана."))

    def _cloud_async(self, work, finished):
        if self._unloading or self._cloud_busy:
            return
        if not self._cloud.available:
            _native_call("toast", "Запусти БРИИИЛИАНТ с параметром --chatgpt.")
            return
        self._cloud_busy = True
        epoch = self._cloud_epoch
        def run():
            try:
                result = work()
            except Exception:
                result = None
            if self._unloading:
                if isinstance(result, dict):
                    self._revoke_grant(result.get("grant"))
                return
            def deliver():
                if self._unloading or epoch != self._cloud_epoch:
                    if isinstance(result, dict):
                        self._revoke_grant(result.get("grant"))
                    return
                self._cloud_busy = False
                if result is None:
                    _native_call("toast", "ChatGPT: подключение или запрос не выполнен. Проверь вход, лимиты и сеть. Нет перехода на платный API.")
                    return
                finished(result)
            _native_call("run_on_main", deliver, 0)
        threading.Thread(target=run, daemon=True).start()

    def _connect_cloud(self, login=False):
        if self._cloud_busy or self._unloading:
            return
        if self._provider == "chatgpt":
            _native_call("toast", "Сначала переключись на локальную Qwen, затем меняй аккаунт или модель.")
            return
        self._cloud_catalog = []
        self._cloud_model = None
        self._cloud_epoch += 1
        def done(result):
            rows = result.get("models")
            if not isinstance(rows, list) or not rows:
                _native_call("toast", "ChatGPT: нет доступных моделей.")
                return
            self._cloud_catalog = rows
            self._choose_cloud_model()
        _native_call("toast", "ChatGPT: проверяю официальный вход и список моделей.")
        self._cloud_async(lambda: self._cloud.job("login" if login else "connect", {},
                                                  self._cloud_lifetime, timeout=300), done)

    def _choose_cloud_model(self, _view=None):
        if self._provider == "chatgpt" or self._cloud_busy:
            return
        if not self._cloud_catalog:
            self._connect_cloud()
            return
        from ui.alert import AlertDialogBuilder
        rows = list(self._cloud_catalog)
        epoch = self._cloud_epoch
        def select(dialog, which):
            if (self._unloading or self._cloud_epoch != epoch or self._provider != "local"
                    or not 0 <= which < len(rows)):
                return
            self._cloud_model = rows[which]["slug"]
            _native_call("toast", "ChatGPT: выбрана модель " + rows[which]["name"])
            self._confirm_cloud()
        (AlertDialogBuilder().set_title("Модель ChatGPT")
         .set_items([r["name"] for r in rows], select)
         .set_negative_button("Отмена").show())

    def _confirm_cloud(self, _view=None):
        if self._provider == "chatgpt" or self._cloud_busy:
            return
        if not self._cloud_model:
            self._choose_cloud_model()
            return
        from ui.alert import AlertDialogBuilder
        model, epoch = self._cloud_model, self._cloud_epoch
        def confirm(*_):
            if (self._unloading or self._cloud_epoch != epoch or self._provider != "local"
                    or self._cloud_model != model):
                return
            self._cloud_async(
                lambda: self._cloud.rpc("arm", {"model": model, "confirm": True,
                                                "credits_disabled": True}),
                lambda result: self._switch_provider("chatgpt", result.get("grant")))
        (AlertDialogBuilder().set_title("Облачный анализ ChatGPT")
         .set_message("Модель: " + model + ". Запросы используют лимиты твоего плана ChatGPT Work/Codex. "
                      "Проверь Settings → Usage и отключи дополнительные credits. "
                      "Текст выбранных чатов будет передаваться OpenAI только после отдельного разрешения каждого чата. "
                      "До 36 реплик на запрос, имена и ID заменяются псевдонимами, но сам текст может содержать личные данные. "
                      "Лимит приложения: 8 попыток в сутки, минимум 30 секунд между запросами. store:false не исключает все служебные данные. "
                      "Без автоматического платного API или перехода на другую модель.")
         .set_positive_button("Credits отключены, согласен", confirm)
         .set_negative_button("Отмена").show())

    def _local_provider(self, _view=None):
        if self._provider == "chatgpt" and not self._cloud_busy:
            self._switch_provider("local")

    def _disconnect_cloud(self, _view=None):
        if self._unloading or self._cloud_busy:
            return
        if not self._cloud.available:
            _native_call("toast", "Запусти БРИИИЛИАНТ с параметром --chatgpt.")
            return
        from ui.alert import AlertDialogBuilder
        epoch = self._cloud_epoch
        def confirm(*_):
            if self._unloading or self._cloud_busy or self._cloud_epoch != epoch:
                return
            if self._provider == "chatgpt":
                self._switch_provider("local")
            self._cloud_catalog = []
            self._cloud_model = None
            self._cloud_epoch += 1
            self._cloud_async(lambda: self._cloud.job("logout", {}, self._cloud_lifetime, timeout=230),
                              lambda _: _native_call("toast", "ChatGPT отключён в БРИИИЛИАНТЕ. "
                                  "Удалённое разрешение можно проверить в настройках ChatGPT."))
        (AlertDialogBuilder().set_title("Отключить аккаунт ChatGPT?")
         .set_message("Остановить облачный анализ и удалить сохранённые OAuth-токены этого проекта. "
                      "Это также отключит экспериментальный клиент SIWC БРИИИЛИАНТА, "
                      "но не выйдет из обычного ChatGPT или Telegram. Локальная Qwen останется доступна.")
         .set_positive_button("Отключить аккаунт", confirm)
         .set_negative_button("Отмена").show())

    def _suspend_cloud(self):
        if self._provider != "chatgpt" or self._cloud_halted:
            return
        self._cloud_halted = True
        self._history_runs.clear()
        for account, peer in tuple(self._modes):
            self._controller.cancel_pending(account, peer)
        self._release_cloud_grant()

    def _cloud_status(self, _view=None):
        def display(result):
            # No message content, chat IDs, names or OAuth details.
            text = ("ChatGPT: задач начато " + str(int(result.get("started", 0))) +
                    ", валидных ответов " + str(int(result.get("validated", 0))) +
                    ", ошибок " + str(int(result.get("failed", 0))) +
                    ", отменено " + str(int(result.get("cancelled", 0))) +
                    ". Облачное разрешение: " + ("активно" if result.get("armed") else "выключено") +
                    ". Последний результат: " + str(result.get("last_category") or result.get("last_error") or "нет") +
                    ". Модель: " + str(result.get("last_model") or "не выбрана"))
            _native_call("toast", text)
        self._cloud_async(lambda: self._cloud.rpc("status"), display)

    def _badge_status(self, _view=None):
        s = self._publish_stats
        _native_call("toast", "Передача оценок в native bridge: " + str(s["shown"]) +
                     ", снятий: " + str(s["cleared"]) + ", ошибок вызова: " + str(s["bridge_errors"]) +
                     ". Это не проверка фактической отрисовки.")

    def on_plugin_unload(self):
        self._unloading = True
        self._cloud_lifetime.set()
        self._release_cloud_grant()
        self._history_runs.clear()
        controller = getattr(self, "_controller", None)
        diagnostic = getattr(self, "_diagnostic", None)
        self._diagnostic = None
        try:
            if controller is not None:
                controller.close()
        finally:
            try:
                if diagnostic is not None:
                    diagnostic.close()
            finally:
                # Always revoke native opt-in and badges, even on cleanup errors.
                _native_call("clear_brilliant_badges")

    def create_settings(self):
        # Real SDK 1.4.6.5 settings action; no chat or history is accessed.
        from ui.settings import Header, Text
        return [
            Header("Движок анализа"),
            Text("Локальная Qwen", subtext="Не передаёт переписку в облако.", on_click=self._local_provider),
            Text("Мой ChatGPT: подключить аккаунт", subtext="Использовать существующий официальный OAuth-вход и получить модели.",
                 on_click=lambda *_: self._connect_cloud()),
            Text("Войти через ChatGPT", subtext="Открыть официальный OAuth в системном браузере.",
                 on_click=lambda *_: self._connect_cloud(login=True)),
            Text("Мой ChatGPT: выбрать модель", subtext="После выбора потребуется отдельное согласие на облако и лимиты.",
                 on_click=self._choose_cloud_model),
            Text("Мой ChatGPT: включить анализ", subtext="Каждый чат должен быть разрешён отдельно; при перезапуске облако выключается.",
                 on_click=self._confirm_cloud),
            Text("Мой ChatGPT: состояние", subtext="Счётчики задач без содержимого сообщений; это не остаток лимита Plus.",
                 on_click=self._cloud_status),
            Text("Мой ChatGPT: отключить аккаунт", subtext="Удалить OAuth-токены проекта только после подтверждения.",
                 on_click=self._disconnect_cloud),
            Text("Состояние передачи оценок", subtext="Диагностика native bridge без текста и идентификаторов.",
                 on_click=self._badge_status),
            Header("Локальная диагностика"), Text(
                "Самопроверка БРИИИЛИАНТА",
                subtext="Три вымышленные реплики, только локальная модель. Переписки не используются.",
                on_click=self._run_diagnostic,
            )]

    def _run_diagnostic(self, _view=None):
        if self._unloading or self._diagnostic is not None:
            return
        diagnostic = None
        try:
            diagnostic = EmbeddedController(local_infer=local_backend("http://127.0.0.1:8080"), cooldown=0)
            self._diagnostic = diagnostic
            account, chat = "brilliant-diagnostic", "synthetic-only"
            rows = [Message(account, chat, 1, "А", "Не успеваю закончить задание."),
                    Message(account, chat, 2, "Б", "Могу помочь разобраться."),
                    Message(account, chat, 3, "А", "Спасибо, это поможет.")]
            diagnostic.set_mode(account, chat, "all")
            future = diagnostic.review_history(account, chat, rows, [2], user_confirmed=True)[0]
            _native_call("toast", "БРИИИЛИАНТ: проверка локальной модели началась.")

            def completed(done):
                try:
                    answer = done.result()
                    ok = answer is not None and answer.message_id == 2
                except Exception:
                    ok = False
                finally:
                    diagnostic.close()

                def report():
                    if self._unloading or self._diagnostic is not diagnostic:
                        return
                    self._diagnostic = None
                    _native_call("toast", "БРИИИЛИАНТ: самопроверка пройдена." if ok else
                                 "БРИИИЛИАНТ: локальная самопроверка не пройдена. Проверь localhost:8080 и разрешение локальной сети.")

                _native_call("run_on_main", report, 0)

            future.add_done_callback(completed)
        except Exception:
            self._diagnostic = None
            if diagnostic is not None:
                diagnostic.close()
            self._notify_local_error()

    def _toggle_chat(self, context):
        context = context or {}
        account = _as_int(context.get("account"), -1)
        peer = _as_int(context.get("dialog_id", context.get("peer")), 0)
        if account < 0 or not peer:
            return
        key = (str(account), str(peer))
        previous = self._modes.get(key, "off")
        mode = {"off": "moments", "moments": "all", "all": "off"}[previous]
        if self._provider == "chatgpt" and self._cloud_halted:
            if previous != "off":
                self._apply_chat_mode(account, peer, "off")
            else:
                _native_call("toast", "ChatGPT остановлен. Переключись на Qwen и подключи ChatGPT заново.")
            return
        if self._provider == "chatgpt" and previous == "off":
            from ui.alert import AlertDialogBuilder
            epoch = self._cloud_epoch
            def confirm(*_):
                if (not self._unloading and self._provider == "chatgpt"
                        and self._cloud_epoch == epoch and self._modes.get(key, "off") == "off"):
                    self._apply_chat_mode(account, peer, "moments")
            (AlertDialogBuilder().set_title("Разрешить ChatGPT для этого чата?")
             .set_message("Разрешить отправку текста сообщений и ограниченного контекста именно этого диалога в OpenAI. "
                          "Убедись, что имеешь право передавать эти сообщения. Будут использоваться лимиты твоего плана. "
                          "Включатся ключевые моменты; повторное действие включает все новые сообщения, затем выключает анализ.")
             .set_positive_button("Разрешить этот чат", confirm)
             .set_negative_button("Отмена").show())
            return
        self._apply_chat_mode(account, peer, mode)

    def _apply_chat_mode(self, account, peer, mode):
        key = (str(account), str(peer))
        # Invalidate the history token BEFORE set_mode cancels Futures (their
        # callbacks may run synchronously). Every mode change ends the old run.
        self._history_runs.pop(key, None)
        try:
            self._controller.set_mode(*key, mode=mode)
        except Exception:
            self._notify_local_error()
            return
        _native_call("set_brilliant_chat_enabled", account, peer, mode != "off")
        self._modes.pop(key, None) if mode == "off" else self._modes.__setitem__(key, mode)
        if self._provider == "local":
            self.set_setting("chat_modes_v2", [f"{a}:{p}:{m}" for (a, p), m in sorted(self._modes.items())])
        if self._provider == "chatgpt":
            _native_call("toast", {"off": "ChatGPT: анализ этого чата выключен.",
                                  "moments": "ChatGPT: разрешены только ключевые моменты этого чата.",
                                  "all": "ChatGPT: разрешены все новые текстовые сообщения этого чата."}[mode])
            return
        _native_call("toast", {"off": "БРИИИЛИАНТ: анализ этого чата выключен.",
                              "moments": "БРИИИЛИАНТ: только ключевые моменты.",
                              "all": "БРИИИЛИАНТ: анализ всех новых текстовых сообщений."}[mode])
        # No chat title, sender, text, ID or prompt is written to a log.

    def on_update_hook(self, update_name, account, update):
        """Consume only Brilliant's opt-in-gated native events, never generic updates."""
        if update_name not in (
            "brilliantSeedContext", "brilliantNewMessage", "brilliantMessageEdited",
            "brilliantMessageDeleted",
        ):
            return
        if not isinstance(update, dict):
            return
        account_key = str(_as_int(account, 0))
        peer = _as_int(update.get("dialog_id"), 0)
        if _as_int(account, -1) < 0 or peer == 0:
            return
        chat_key = str(peer)
        # Do not even inspect message text for a chat which is not opted in.
        if self._controller.mode(account_key, chat_key) == "off":
            return
        if (self._provider == "chatgpt" and self._cloud_halted
                and update_name in ("brilliantNewMessage", "brilliantSeedContext")):
            return
        if update_name == "brilliantSeedContext":
            try:
                rows = update.get("messages")
                if isinstance(rows, list):
                    messages = [_message_from_native(account_key, peer, row)
                                for row in rows[:30] if isinstance(row, dict) and not row.get("service")]
                    messages = [message for message in messages if message is not None]
                    if messages:
                        self._controller.seed_visible_context(
                            account_key, chat_key, messages, user_confirmed=True,
                        )
            except Exception:
                self._notify_local_error()
        elif update_name == "brilliantNewMessage":
            message_id = _as_int(update.get("id"), -1)
            if update.get("service") or not 0 < message_id < (1 << 56):
                return
            text = update.get("text")
            if not isinstance(text, str) or not text.strip():
                return
            try:
                future = self._controller.on_new_message(Message(
                    account=account_key,
                    chat=chat_key,
                    id=message_id,
                    author=str(update.get("author") or update.get("sender_id") or "unknown"),
                    text=text,
                    date=str(update.get("date") or ""),
                ))
                self._watch_future(future)
            except Exception:
                self._notify_local_error()
        elif update_name == "brilliantMessageEdited":
            try:
                message_id = _as_int(update.get("id"), -1)
                if 0 < message_id < (1 << 56):
                    self._history_runs.pop((account_key, chat_key), None)
                    message = _message_from_native(account_key, peer, update)
                    if message is None or update.get("service"):
                        # A removed caption/empty edit is still an invalidation.
                        self._controller.on_delete(account_key, chat_key, message_id)
                    else:
                        self._controller.on_edit(message)
            except Exception:
                self._notify_local_error()
        elif update_name == "brilliantMessageDeleted":
            message_id = _as_int(update.get("id"), -1)
            if 0 < message_id < (1 << 56):
                try:
                    self._history_runs.pop((account_key, chat_key), None)
                    self._controller.on_delete(account_key, chat_key, message_id)
                except Exception:
                    self._notify_local_error()

    def _review_selected_message(self, context):
        """Manual old-message action; native menu patch supplies only loaded neighbours."""
        context = context or {}
        account_value = _as_int(context.get("account"), -1)
        peer_value = _as_int(context.get("dialog_id", context.get("peer")), 0)
        if account_value < 0 or peer_value == 0:
            return
        account = str(account_value)
        peer = str(peer_value)
        if self._controller.mode(account, peer) == "off":
            return
        if self._provider == "chatgpt" and self._cloud_halted:
            return
        target_id = _as_int(context.get("message_id"), -1)
        raw_messages = context.get("messages")
        if not 0 < target_id < (1 << 56) or not isinstance(raw_messages, list) or not raw_messages:
            return
        try:
            messages = []
            for row in raw_messages[:36]:
                if not isinstance(row, dict) or row.get("service"):
                    continue
                message = _message_from_native(account, peer, row)
                if message is not None:
                    messages.append(message)
            # The menu click is the explicit confirmation; no history is fetched here.
            # If the selected message is the latest loaded item, seed the next live
            # message window from the final 30 already-loaded bubbles.
            if messages and messages[-1].id == target_id:
                self._controller.seed_visible_context(
                    account, peer, messages[-30:], user_confirmed=True,
                )
            futures = self._controller.review_history(
                account, peer, messages, [target_id], user_confirmed=True,
            )
            for future in futures or ():
                self._watch_future(future)
        except Exception:
            self._notify_local_error()

    def _review_loaded_history(self, context):
        """Review exactly the messages already loaded in the clicked chat's UI."""
        context = context or {}
        account_value = _as_int(context.get("account"), -1)
        peer_value = _as_int(context.get("dialog_id", context.get("peer")), 0)
        if account_value < 0 or peer_value == 0:
            return
        account, peer = str(account_value), str(peer_value)
        key = (account, peer)
        if self._controller.mode(account, peer) == "off":
            _native_call("toast", "Сначала включи анализ этого чата.")
            return
        if key in self._history_runs:
            self._history_runs.pop(key, None)
            self._controller.cancel_pending(account, peer)
            _native_call("toast", "БРИИИЛИАНТ: анализ истории остановлен; готовые оценки сохранены.")
            return
        if self._provider == "chatgpt" and self._cloud_halted:
            return
        raw = context.get("messages")
        if not isinstance(raw, list) or not raw:
            return
        if len(raw) > 5000:
            _native_call("toast", "Для локального анализа поддерживается не более 5000 загруженных сообщений.")
            return
        try:
            messages = [message for row in raw if isinstance(row, dict) and not row.get("service")
                        if (message := _message_from_native(account, peer_value, row)) is not None]
            ids = [message.id for message in messages]
            if not ids or len(ids) != len(set(ids)):
                return
            if self._provider == "chatgpt":
                ids = ids[-8:]  # Explicit cloud safety cap, not an unlimited history upload.
            batch_size = 1 if self._provider == "chatgpt" else 20
            # Only the loaded in-memory snapshot is evaluated; no Telegram history API is called.
            self._controller.seed_visible_context(account, peer, messages[-30:], user_confirmed=True)
            token = object()
            self._history_runs[key] = token
            _native_call("toast", f"БРИИИЛИАНТ: анализ загруженной истории ({len(ids)} сообщений).")

            def submit(index):
                if (self._unloading or self._history_runs.get(key) is not token
                        or self._controller.mode(account, peer) == "off"):
                    return
                if index >= len(ids):
                    self._history_runs.pop(key, None)
                    _native_call("toast", f"БРИИИЛИАНТ: анализ истории завершён ({len(ids)} сообщений).")
                    return
                try:
                    # The shared controller permits 40 targets/40 queued futures.
                    # Reserve capacity for new-message events while reviewing history.
                    futures = self._controller.review_history(
                        account, peer, messages, ids[index:index + batch_size], user_confirmed=True,
                    )
                    if not futures:
                        self._history_runs.pop(key, None)
                        return
                    for future in futures:
                        self._watch_future(future)

                    # A batch may reuse already-pending Futures; the last
                    # target is not necessarily the last to finish. Never wait
                    # for another Future inside a completion callback.
                    pending = set(futures)
                    lock = threading.Lock()
                    def completed(done):
                        with lock:
                            pending.discard(done)
                            if pending:
                                return

                        def advance():
                            if self._unloading or self._history_runs.get(key) is not token:
                                return
                            if any(f.cancelled() or f.exception() is not None or f.result() is None for f in futures):
                                self._history_runs.pop(key, None)
                                self._notify_local_error()
                            else:
                                submit(index + batch_size)

                        _native_call("run_on_main", advance, 0)

                    for future in tuple(pending):
                        future.add_done_callback(completed)
                except Exception:
                    self._history_runs.pop(key, None)
                    self._notify_local_error()

            submit(0)
        except Exception:
            self._history_runs.pop(key, None)
            self._notify_local_error()

    def _watch_future(self, future):
        if future is None or not callable(getattr(future, "add_done_callback", None)):
            return

        epoch = self._cloud_epoch
        def completed(done):
            if self._unloading or epoch != self._cloud_epoch:
                return
            if done.cancelled():
                return
            try:
                failed = done.exception() is not None
            except Exception:
                failed = True
            if failed:
                def report():
                    if not self._unloading and epoch == self._cloud_epoch:
                        self._notify_local_error()
                _native_call("run_on_main", report, 0)
            else:
                with self._error_lock:
                    self._local_error_notified = False

        try:
            future.add_done_callback(completed)
        except Exception:
            self._notify_local_error()

    def _notify_local_error(self):
        if self._unloading:
            return
        with self._error_lock:
            if self._local_error_notified:
                return
            self._local_error_notified = True
        if self._provider == "chatgpt":
            self._suspend_cloud()
        _native_call(
            "toast",
            ("ChatGPT: анализ не выполнен. Запрос мог израсходовать лимит. "
             "Переключись на Qwen и подключи ChatGPT заново. Автоматического повтора нет."
             if self._provider == "chatgpt" else
             "Локальный анализ не выполнен. Проверь, что llama-server запущен на 127.0.0.1:8080 и модель загружена."),
        )

    def _repaint_native(self, account, chat, message_id):
        """Queue, never wait on the GUI from the model worker."""
        if self._unloading:
            return

        def publish_current():
            # Re-read the controller on the GUI thread: a queued worker
            # result may have been invalidated by off/edit/delete/unload.
            if self._unloading:
                return
            try:
                badge = self._controller.get_badge(account, chat, message_id)
                if badge is None or badge.category not in BADGE_LABELS:
                    result = _native_call("set_brilliant_badge", int(account), int(chat), int(message_id), "", "")
                    self._publish_stats["cleared" if result is True else "bridge_errors"] += 1
                else:
                    result = _native_call("set_brilliant_badge", int(account), int(chat), int(message_id),
                                 badge.category, BADGE_LABELS[badge.category] + "\n" +
                                 ("ChatGPT: " if self._provider == "chatgpt" else "") + badge.explanation)
                    self._publish_stats["shown" if result is True else "bridge_errors"] += 1
            except Exception:
                self._notify_local_error()

        _native_call("run_on_main", publish_current, 0)


def _native_call(name, *args):
    try:
        import _extera
        method = getattr(_extera, name, None)
        return method(*args) if callable(method) else None
    except Exception:
        # Never log exception strings: they may contain private message content.
        return None


def _require_native_patch():
    try:
        import _extera
        required = (
            "run_on_main",
            "set_brilliant_badge",
            "set_brilliant_chat_enabled",
            "clear_brilliant_badges",
        )
        if not all(callable(getattr(_extera, name, None)) for name in required):
            raise RuntimeError
    except Exception:
        raise RuntimeError(
            "Нативный патч exDesktop 7.5.1.2 не установлен; плагин не будет работать как отдельное окно."
        ) from None


def _message_from_native(account, peer, row):
    row_dialog = row.get("dialog_id")
    expected_peer = _as_int(peer, 0)
    if row_dialog is not None and _as_int(row_dialog, 0) != expected_peer:
        return None
    text = row.get("text")
    if not isinstance(text, str) or not text.strip():
        return None
    message_id = _as_int(row.get("id"), -1)
    if not 0 < message_id < (1 << 56):
        return None
    return Message(
        account=str(account),
        chat=str(peer),
        id=message_id,
        author=str(row.get("author") or row.get("sender_id") or "unknown"),
        text=text,
        date=str(row.get("date") or ""),
    )


def _as_int(value, default):
    # Native account/session and typed peer IDs are decimal strings; accepting
    # JSON floats would silently round identifiers above 2**53.
    if type(value) is int:
        return value
    if isinstance(value, str) and value and (value.isascii()
            and value.lstrip("-").isdigit()):
        try:
            return int(value)
        except ValueError:
            pass
    return default

