from __future__ import annotations

import ast
from concurrent.futures import Future
from dataclasses import dataclass
import importlib
import importlib.machinery
import importlib.util
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[4]
SOURCE = ROOT / "telegram-integration" / "windows" / "brilliant_plugin.py"
RELEASE = ROOT / "telegram-integration" / "windows" / "dist" / "brilliant_telegram_windows.plugin"
SHARED = ROOT / "telegram-integration" / "shared"
PLUGIN_ID = "brilliant_telegram_windows"
RUNTIME_FILES = {
    "telegram-integration/shared/brilliant_embedded_controller.py",
    "product/brilliant_local_engine.py",
    "product/brilliant_app_core.py",
}


@dataclass
class FakeMenuItemData:
    menu_type: str
    text: str
    on_click: object
    item_id: str | None = None


class FakeMenuItemType:
    CHAT_ACTION_MENU = "chat_action_menu"
    MESSAGE_CONTEXT_MENU = "message_context_menu"


class FakeBasePlugin:
    def __init__(self):
        self.settings = {}
        self.menu_items = []

    def add_menu_item(self, item):
        self.menu_items.append(item)
        return item.item_id

    def remove_menu_item(self, item_id):
        self.menu_items[:] = [item for item in self.menu_items if item.item_id != item_id]

    def get_setting(self, key, default=None):
        return self.settings.get(key, default)

    def set_setting(self, key, value, reload_settings=False):
        self.settings[key] = value


class TrapUpdate(dict):
    def __init__(self, *args, forbidden=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.forbidden = set(forbidden)

    def get(self, key, default=None):
        if key in self.forbidden:
            raise AssertionError(f"unexpected read of {key}")
        return super().get(key, default)


def load_plugin(path: Path, module_name: str):
    loader = importlib.machinery.SourceFileLoader(module_name, str(path))
    spec = importlib.util.spec_from_loader(module_name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    loader.exec_module(module)
    return module


class PackagedWindowsPluginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old_project_root = os.environ.get("BRILLIANT_PROJECT_ROOT")
        os.environ.pop("BRILLIANT_PROJECT_ROOT", None)
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        if str(SHARED) not in sys.path:
            sys.path.insert(0, str(SHARED))

        base = types.ModuleType("base_plugin")
        base.BasePlugin = FakeBasePlugin
        base.MenuItemData = FakeMenuItemData
        base.MenuItemType = FakeMenuItemType
        cls.old_base_plugin = sys.modules.get("base_plugin")
        sys.modules["base_plugin"] = base

        cls.controller = importlib.import_module("controller")
        cls.temp_root = tempfile.TemporaryDirectory(prefix="brilliant-exdesktop-installed-")
        cls.installed_path = (
            Path(cls.temp_root.name) / "exDesktop" / "plugins" / PLUGIN_ID
            / "brilliant_telegram_windows.plugin"
        )
        cls.installed_path.parent.mkdir(parents=True)
        shutil.copyfile(RELEASE, cls.installed_path)
        cls.plugin_data = Path(cls.temp_root.name) / ".data" / PLUGIN_ID
        file_utils = types.ModuleType("file_utils")
        file_utils.get_plugin_dir = lambda plugin_id=None: (
            str(cls.plugin_data) if plugin_id == PLUGIN_ID else None
        )
        cls.old_file_utils = sys.modules.get("file_utils")
        sys.modules["file_utils"] = file_utils

    @classmethod
    def tearDownClass(cls):
        sys.modules.pop("controller", None)
        sys.modules.pop("base_plugin", None)
        sys.modules.pop("file_utils", None)
        if cls.old_base_plugin is not None:
            sys.modules["base_plugin"] = cls.old_base_plugin
        if cls.old_file_utils is not None:
            sys.modules["file_utils"] = cls.old_file_utils
        if cls.old_project_root is None:
            os.environ.pop("BRILLIANT_PROJECT_ROOT", None)
        else:
            os.environ["BRILLIANT_PROJECT_ROOT"] = cls.old_project_root
        cls.temp_root.cleanup()

    def setUp(self):
        self.inference_done = threading.Event()
        self.inference_calls = []
        self.bridge_calls = []
        self.fake_native = types.ModuleType("_extera")
        self.fake_native.set_brilliant_chat_enabled = (
            lambda *args: self.bridge_calls.append(("enabled", args)) or True
        )
        self.fake_native.set_brilliant_badge = (
            lambda *args: self.bridge_calls.append(("badge", args)) or True
        )
        self.fake_native.clear_brilliant_badges = (
            lambda *args: self.bridge_calls.append(("clear", args)) or True
        )
        self.fake_native.run_on_main = lambda callback, delay=0: callback()
        self.fake_native.toast = (
            lambda *args: self.bridge_calls.append(("toast", args)) or True
        )
        self.old_native = sys.modules.get("_extera")
        sys.modules["_extera"] = self.fake_native

        def backend(endpoint):
            if endpoint != "http://127.0.0.1:8080":
                raise AssertionError("plugin attempted a non-local inference endpoint")

            def infer(context, target_id, cancel_event):
                self.inference_calls.append((list(context), target_id))
                target = next(row for row in context if row["id"] == target_id)
                result = {
                    "target_message_id": target_id,
                    "author": target["who"],
                    "category": "good",
                    "evidence_ids": [],
                    "explanation": "Синтетическая локальная проверка.",
                }
                self.inference_done.set()
                return result

            return infer

        embedded = types.ModuleType("brilliant_embedded_controller")
        embedded.EmbeddedController = self.controller.EmbeddedController
        embedded.Message = self.controller.Message
        embedded.local_backend = backend
        self.old_embedded = sys.modules.get("brilliant_embedded_controller")
        sys.modules["brilliant_embedded_controller"] = embedded
        self.module_name = "brilliant_packaged_test_" + str(id(self))
        self.module = load_plugin(self.installed_path, self.module_name)
        self.plugin = self.module.BrilliantPlugin()
        self.plugin.on_plugin_load()

    def tearDown(self):
        if getattr(self.plugin, "_controller", None) is not None:
            self.plugin.on_plugin_unload()
        sys.modules.pop(self.module_name, None)
        if self.old_embedded is None:
            sys.modules.pop("brilliant_embedded_controller", None)
        else:
            sys.modules["brilliant_embedded_controller"] = self.old_embedded
        if self.old_native is None:
            sys.modules.pop("_extera", None)
        else:
            sys.modules["_extera"] = self.old_native

    def toggle_to_all(self, account=7, peer=-100123):
        context = {"account": account, "dialog_id": peer}
        self.plugin._toggle_chat(context)
        self.plugin._toggle_chat(context)
        self.assertEqual(self.plugin._controller.mode(str(account), str(peer)), "all")

    def wait_for_badge(self, account, peer, message_id):
        self.assertTrue(self.inference_done.wait(3), "synthetic local inference did not run")
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            badge = self.plugin._controller.get_badge(str(account), str(peer), message_id)
            if badge is not None:
                return badge
            time.sleep(0.01)
        self.fail("controller did not publish the synthetic badge")

    def test_release_is_exactly_generated_from_canonical_source_template(self):
        self.assertTrue(SOURCE.is_file())
        self.assertTrue(RELEASE.is_file())
        source = SOURCE.read_text(encoding="utf-8")
        release = RELEASE.read_text(encoding="utf-8")
        placeholder = "_RUNTIME_SOURCE = {}"
        self.assertEqual(source.count(placeholder), 1)
        runtime = self.module._RUNTIME_SOURCE
        self.assertEqual(set(runtime), RUNTIME_FILES)
        self.assertGreater(sum(len(content) for content in runtime.values()), 5000)
        # A deployable single-file plugin is necessarily larger than the source
        # template: it embeds the generated runtime source dictionary.
        expected = source.replace(placeholder, f"_RUNTIME_SOURCE = {runtime!r}", 1)
        self.assertEqual(release, expected)

    def test_dist_contains_only_the_single_installable_plugin(self):
        artifacts = sorted(path.name for path in RELEASE.parent.iterdir() if path.is_file())
        self.assertEqual(artifacts, [RELEASE.name])
        old_poc = ROOT / "telegram-integration" / "windows" / "plugin" / "brilliant_telegram_windows.plugin"
        self.assertFalse(old_poc.exists())
        self.assertEqual(self.module.ROOT.resolve(),
                         (self.plugin_data / "runtime").resolve())

    def test_embedded_runtime_manifest_is_complete_and_matches_sources(self):
        runtime = self.module._RUNTIME_SOURCE
        self.assertEqual(set(runtime), RUNTIME_FILES)
        controller_text = (
            ROOT / "telegram-integration" / "shared" / "controller.py"
        ).read_text(encoding="utf-8").replace(
            "from local_engine import _http_json, analyze_local",
            "from brilliant_local_engine import _http_json, analyze_local",
        )
        local_engine_text = (ROOT / "product" / "local_engine.py").read_text(
            encoding="utf-8"
        ).replace(
            "from .app_core import selected_context",
            "from brilliant_app_core import selected_context",
        ).replace(
            "from app_core import selected_context",
            "from brilliant_app_core import selected_context",
        )
        expected = {
            "telegram-integration/shared/brilliant_embedded_controller.py": controller_text,
            "product/brilliant_local_engine.py": local_engine_text,
            "product/brilliant_app_core.py": (ROOT / "product" / "app_core.py").read_text(encoding="utf-8"),
        }
        for name, content in expected.items():
            with self.subTest(runtime_file=name):
                self.assertEqual(runtime[name], content)

    def test_installed_sandbox_path_uses_plugin_owned_runtime_without_files_permission(self):
        with tempfile.TemporaryDirectory(prefix="brilliant-plugin-data-") as temp:
            plugin_data = Path(temp) / ".data" / PLUGIN_ID
            sandbox_home = Path(temp) / "plugin_home"
            sandbox_home.mkdir()
            old_plugin_data = self.__class__.plugin_data
            old_file = self.module.__file__
            try:
                self.__class__.plugin_data = plugin_data
                self.module.__file__ = str(self.installed_path)
                with mock.patch.object(Path, "home", return_value=sandbox_home):
                    with mock.patch.dict(os.environ, {"BRILLIANT_PROJECT_ROOT": ""}):
                        runtime_root = self.module._find_project_root()
                runtime_root = Path(runtime_root)
                self.assertEqual(runtime_root.resolve(), (plugin_data / "runtime").resolve())
                for name in RUNTIME_FILES:
                    self.assertTrue((runtime_root / Path(name)).is_file(), name)
            finally:
                self.module.__file__ = old_file
                self.__class__.plugin_data = old_plugin_data

    def test_runtime_update_replaces_stale_owned_source(self):
        target = self.module.ROOT / "telegram-integration/shared/brilliant_embedded_controller.py"
        expected = self.module._RUNTIME_SOURCE["telegram-integration/shared/brilliant_embedded_controller.py"]
        target.write_text("# stale runtime\n", encoding="utf-8")
        self.assertFalse(self.module._bundle_matches(self.module.ROOT))
        self.assertEqual(self.module._find_project_root(), self.module.ROOT)
        self.assertEqual(target.read_text(encoding="utf-8"), expected)
        self.assertTrue(self.module._bundle_matches(self.module.ROOT))

    def test_generated_runtime_modules_import_from_installed_plugin_data(self):
        with tempfile.TemporaryDirectory(prefix="brilliant-runtime-import-") as temp:
            old_plugin_data = self.__class__.plugin_data
            old_file = self.module.__file__
            inserted_paths = []
            module_names = (
                "brilliant_embedded_controller",
                "brilliant_local_engine",
                "brilliant_app_core",
            )
            previous_modules = {name: sys.modules.pop(name, None) for name in module_names}
            try:
                self.__class__.plugin_data = Path(temp) / ".data" / PLUGIN_ID
                self.module.__file__ = str(self.installed_path)
                sandbox_home = Path(temp) / "plugin_home"
                sandbox_home.mkdir()
                with mock.patch.object(Path, "home", return_value=sandbox_home):
                    with mock.patch.dict(os.environ, {"BRILLIANT_PROJECT_ROOT": ""}):
                        runtime_root = Path(self.module._find_project_root())
                for search_path in (
                    runtime_root / "product",
                    runtime_root / "telegram-integration" / "shared",
                ):
                    if str(search_path) not in sys.path:
                        sys.path.insert(0, str(search_path))
                        inserted_paths.append(str(search_path))
                embedded = importlib.import_module("brilliant_embedded_controller")
                local_engine = importlib.import_module("brilliant_local_engine")
                app_core = importlib.import_module("brilliant_app_core")
                self.assertTrue(callable(embedded.EmbeddedController))
                self.assertTrue(callable(embedded.local_backend))
                self.assertTrue(callable(local_engine._loopback_endpoint))
                self.assertTrue(callable(app_core.selected_context))
            finally:
                self.module.__file__ = old_file
                self.__class__.plugin_data = old_plugin_data
                for search_path in inserted_paths:
                    try:
                        sys.path.remove(search_path)
                    except ValueError:
                        pass
                for name in module_names:
                    sys.modules.pop(name, None)
                    if previous_modules[name] is not None:
                        sys.modules[name] = previous_modules[name]

    def test_metadata_declares_only_messages_read(self):
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"), filename=str(SOURCE))
        values = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                try:
                    values[node.targets[0].id] = ast.literal_eval(node.value)
                except (ValueError, TypeError):
                    pass
        self.assertEqual(values["__id__"], PLUGIN_ID)
        self.assertEqual(values["__min_version__"], "7.5.1.2")
        self.assertEqual(values["__sdk_version__"], "1.4.6.5")
        self.assertEqual(values["__permissions__"], ["messages.read"])

    def test_client_id_promotion_is_exact_and_duplicate_delivery_is_ignored(self):
        self.toggle_to_all()
        invalid = TrapUpdate({"dialog_id": -100123, "id": "-288230376151711743"}, forbidden=("text",))
        self.plugin.on_update_hook("brilliantNewMessage", 7, invalid)
        self.assertFalse(self.inference_calls)
        confirmed_id = 9007199254740997
        update = {"dialog_id": -100123, "id": str(confirmed_id),
                  "author": "Synthetic", "text": "Synthetic confirmed message"}
        self.plugin.on_update_hook("brilliantNewMessage", 7, update)
        self.plugin.on_update_hook("brilliantNewMessage", 7, update)
        self.wait_for_badge(7, -100123, confirmed_id)
        self.assertEqual([call[1] for call in self.inference_calls], [confirmed_id])
        self.assertEqual([m.id for m in self.plugin._controller._texts[("7", "-100123")]], [confirmed_id])
        self.plugin._toggle_chat({"account": 7, "dialog_id": -100123})
        self.assertIsNone(self.plugin._controller.get_badge("7", "-100123", confirmed_id))
        self.plugin.on_update_hook("brilliantNewMessage", 7,
                                   TrapUpdate(update, forbidden=("text",)))
        self.assertEqual(len(self.inference_calls), 1)

    def test_stable_native_account_and_typed_peer_ids_are_exact_decimal_strings(self):
        account = "9007199254740997"
        peer = "9007199254741119"
        self.plugin._toggle_chat({"account": account, "dialog_id": peer})
        self.assertEqual(self.plugin._controller.mode(account, peer), "moments")
        self.assertIn(("enabled", (int(account), int(peer), True)), self.bridge_calls)
        self.assertEqual(self.plugin.settings["chat_modes_v2"], [f"{account}:{peer}:moments"])
        self.assertNotIn("chat_modes", self.plugin.settings)
        self.assertEqual(self.plugin._controller.mode("9007199254740996", peer), "off")
        self.assertEqual(self.plugin._controller.mode(account, "9007199254741120"), "off")
        self.plugin.on_update_hook("brilliantNewMessage", account, {
            "dialog_id": peer, "id": "17", "author": "Тест", "text": "Синтетическое сообщение",
        })
        self.assertEqual(self.plugin._controller._texts[(account, peer)][-1].id, 17)
        self.plugin._toggle_chat({"account": float(account), "dialog_id": peer})
        self.plugin._toggle_chat({"account": account, "dialog_id": float(peer)})
        self.plugin._toggle_chat({"dialog_id": peer})
        self.assertEqual(self.plugin._controller.mode(account, peer), "moments")
        self.assertEqual(self.plugin.settings["chat_modes_v2"], [f"{account}:{peer}:moments"])

    def test_legacy_account_index_settings_are_not_restored_into_stable_identity(self):
        plugin = self.module.BrilliantPlugin()
        plugin.settings["chat_modes"] = ["7:-100123:all"]
        plugin.on_plugin_load()
        try:
            self.assertEqual(plugin._controller.mode("7", "-100123"), "off")
            self.assertEqual(plugin._modes, {})
        finally:
            plugin.on_plugin_unload()

    def test_missing_native_bridge_fails_plugin_load_closed(self):
        missing = types.ModuleType("_extera")
        sys.modules["_extera"] = missing
        plugin = self.module.BrilliantPlugin()
        with self.assertRaisesRegex(RuntimeError, "Нативный патч"):
            plugin.on_plugin_load()
        self.assertFalse(hasattr(plugin, "_controller"))
        sys.modules["_extera"] = self.fake_native

    def test_generic_telegram_updates_are_ignored_before_payload_access(self):
        update = TrapUpdate(forbidden=("dialog_id", "id", "text", "messages"))
        self.assertIsNone(self.plugin.on_update_hook("updateNewMessage", 7, update))

    def test_opt_out_custom_event_does_not_read_message_body(self):
        update = TrapUpdate({"dialog_id": -100123}, forbidden=("text", "id", "sender_id"))
        self.assertIsNone(self.plugin.on_update_hook("brilliantNewMessage", 7, update))
        self.assertEqual(self.plugin._controller.mode("7", "-100123"), "off")

    def test_seed_context_is_ignored_before_opt_in_and_capped_after_opt_in(self):
        denied = TrapUpdate({"dialog_id": -100123}, forbidden=("messages",))
        self.plugin.on_update_hook("brilliantSeedContext", 7, denied)
        self.assertNotIn(("7", "-100123"), self.plugin._controller._texts)

        self.plugin._toggle_chat({"account": 7, "dialog_id": -100123})
        rows = [
            {
                "id": message_id,
                "dialog_id": -100123,
                "sender_id": 17,
                "author": "Участник",
                "date": "2026-12-11",
                "text": f"Контекст {message_id}",
            }
            for message_id in range(1, 41)
        ]
        self.plugin.on_update_hook(
            "brilliantSeedContext", 7,
            {"dialog_id": -100123, "messages": rows},
        )
        seeded = self.plugin._controller._texts[("7", "-100123")]
        self.assertEqual(len(seeded), 30)
        self.assertEqual(seeded[0].id, 1)
        self.assertEqual(seeded[-1].id, 30)

    def test_opt_in_routes_custom_event_to_local_backend_and_native_badge(self):
        self.toggle_to_all()
        self.plugin.on_update_hook(
            "brilliantNewMessage",
            7,
            {
                "dialog_id": -100123,
                "id": 501,
                "sender_id": 17,
                "author": "Синтетический автор",
                "date": "2026-12-11",
                "text": "Спасибо, это помогло!",
            },
        )
        badge = self.wait_for_badge(7, -100123, 501)
        self.assertEqual(badge.category, "good")
        self.assertEqual(self.inference_calls[0][1], 501)
        self.assertTrue(any(name == "badge" for name, _ in self.bridge_calls))

    def test_cloud_provider_requires_fresh_chat_consent_and_keeps_local_consent_separate(self):
        self.toggle_to_all()
        local_setting = self.plugin.settings["chat_modes_v2"][:]
        self.plugin._cloud.backend = lambda grant: self.module.local_backend("http://127.0.0.1:8080")
        self.plugin._cloud.rpc = mock.Mock(return_value={"ok": True})
        self.plugin._switch_provider("chatgpt", "test-grant")
        self.assertEqual(self.plugin._provider, "chatgpt")
        self.assertEqual(self.plugin._controller.mode("7", "-100123"), "off")
        self.assertEqual(self.plugin.settings["chat_modes_v2"], local_setting)
        self.assertEqual(len(self.plugin.menu_items), 3)
        self.assertTrue(all("ChatGPT" in item.text for item in self.plugin.menu_items))
        update = TrapUpdate({"dialog_id": -100123, "id": 501}, forbidden=("text",))
        self.plugin.on_update_hook("brilliantNewMessage", 7, update)
        self.assertFalse(self.inference_calls)

        confirms = []
        class FakeAlert:
            def set_title(self, *_): return self
            def set_message(self, *_): return self
            def set_positive_button(self, label, callback):
                confirms.append(callback)
                return self
            def set_negative_button(self, *_): return self
            def show(self): return self
        ui = types.ModuleType("ui")
        alert = types.ModuleType("ui.alert")
        alert.AlertDialogBuilder = FakeAlert
        with mock.patch.dict(sys.modules, {"ui": ui, "ui.alert": alert}):
            self.plugin._toggle_chat({"account": 7, "dialog_id": -100123})
        self.assertEqual(self.plugin._controller.mode("7", "-100123"), "off")
        self.assertEqual(len(confirms), 1)
        confirms[0]()
        self.assertEqual(self.plugin._controller.mode("7", "-100123"), "moments")
        self.plugin._toggle_chat({"account": 7, "dialog_id": -100123})
        self.plugin.on_update_hook("brilliantNewMessage", 7, {
            "dialog_id": -100123, "id": 501, "author": "fixture", "text": "fixture"})
        self.wait_for_badge(7, -100123, 501)
        self.assertEqual(len(self.inference_calls), 1)
        self.plugin._repaint_native("7", "-100123", 501)
        self.assertTrue(any("ChatGPT:" in args[-1] for kind, args in self.bridge_calls
                            if kind == "badge" and args[3]))
        self.plugin._toggle_chat({"account": 7, "dialog_id": -100123})
        self.assertIsNone(self.plugin._controller.get_badge("7", "-100123", 501))
        self.assertEqual(self.plugin.settings["chat_modes_v2"], local_setting)
        self.plugin._switch_provider("local")
        self.assertEqual(self.plugin._controller.mode("7", "-100123"), "all")
        self.assertEqual(len(self.plugin.menu_items), 3)
        self.assertTrue(all("ChatGPT" not in item.text for item in self.plugin.menu_items))

    def test_cloud_history_targets_are_capped_and_unload_revokes_grant(self):
        self.plugin._cloud.backend = lambda grant: self.module.local_backend("http://127.0.0.1:8080")
        self.plugin._cloud.rpc = mock.Mock(return_value={"ok": True})
        self.plugin._switch_provider("chatgpt", "test-grant")
        self.plugin._apply_chat_mode(7, -100123, "all")
        rows = [{"id": idx, "dialog_id": -100123, "author": "fixture", "text": "fixture"}
                for idx in range(1, 21)]
        targets = []
        futures = []
        def fake_review(account, peer, messages, batch, **kwargs):
            targets.extend(batch)
            future = Future()
            futures.append(future)
            return [future]
        with mock.patch.object(self.plugin._controller, "review_history", side_effect=fake_review):
            self.plugin._review_loaded_history({"account": 7, "dialog_id": -100123, "messages": rows})
            for idx in range(8):
                self.assertEqual(targets, list(range(13, 14 + idx)))
                futures[idx].set_result(object())
            self.assertFalse(self.plugin._history_runs)
        self.plugin.on_plugin_unload()
        self.assertIsNone(self.plugin._cloud_grant)
        self.assertTrue(self.plugin._cloud_lifetime.is_set())

    def test_badge_tooltip_uses_the_complete_visible_category_scale(self):
        self.assertEqual(set(self.module.BADGE_LABELS), self.controller.CATEGORIES - {"none"})
        self.assertEqual(self.module.BADGE_LABELS["brilliant"], "Блестящий ход")
        self.assertEqual(self.module.BADGE_LABELS["blunder"], "Зевок")
        self.toggle_to_all()
        self.plugin.on_update_hook("brilliantNewMessage", 7, {
            "dialog_id": -100123, "id": 601, "author": "Тест", "text": "Синтетика",
        })
        self.wait_for_badge(7, -100123, 601)
        self.plugin._repaint_native("7", "-100123", 601)
        self.assertIn(("badge", (7, -100123, 601, "good", "Хороший ход\nСинтетическая локальная проверка.")), self.bridge_calls)

    def test_queued_repaint_rechecks_badge_after_off_and_unload(self):
        callbacks = []
        self.fake_native.run_on_main = lambda callback, delay=0: callbacks.append(callback)
        self.toggle_to_all()
        self.plugin.on_update_hook("brilliantNewMessage", 7, {
            "dialog_id": -100123, "id": 601, "author": "Тест", "text": "Синтетика",
        })
        self.wait_for_badge(7, -100123, 601)
        deadline = time.monotonic() + 2
        while not callbacks and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(callbacks)
        self.plugin._toggle_chat({"account": 7, "dialog_id": -100123})
        for callback in callbacks:
            callback()
        self.assertTrue(all(not args[3] for name, args in self.bridge_calls if name == "badge"))
        self.plugin.on_plugin_unload()
        before = len(self.bridge_calls)
        for callback in callbacks:
            callback()
        self.assertEqual(len(self.bridge_calls), before)

    def test_diagnostic_uses_synthetic_messages_without_native_chat_or_badges(self):
        self.plugin._run_diagnostic()
        deadline = time.monotonic() + 3
        while self.plugin._diagnostic is not None and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertIsNone(self.plugin._diagnostic)
        self.assertEqual(len(self.inference_calls), 1)
        self.assertEqual(self.inference_calls[0][1], 2)
        self.assertEqual(self.plugin._modes, {})
        self.assertFalse(any(name in ("enabled", "badge") for name, _ in self.bridge_calls))
        self.assertTrue(any("самопроверка пройдена" in args[0] for name, args in self.bridge_calls if name == "toast"))

    def test_diagnostic_fails_closed_when_local_server_unavailable(self):
        def offline(*args):
            raise ConnectionRefusedError("synthetic localhost unavailable")
        with mock.patch.object(self.module, "local_backend", return_value=offline):
            self.plugin._run_diagnostic()
            deadline = time.monotonic() + 3
            while self.plugin._diagnostic is not None and time.monotonic() < deadline:
                time.sleep(0.01)
        self.assertIsNone(self.plugin._diagnostic)
        self.assertEqual(self.plugin._modes, {})
        self.assertFalse(any(name in ("enabled", "badge") for name, _ in self.bridge_calls))
        self.assertTrue(any("самопроверка не пройдена" in args[0] for name, args in self.bridge_calls if name == "toast"))

    def test_manual_history_uses_only_selected_message_and_loaded_context(self):
        self.toggle_to_all()
        rows = [
            {
                "id": message_id,
                "dialog_id": -100123,
                "sender_id": 17,
                "author": "Участник",
                "date": "2026-12-11",
                "text": f"Синтетическое сообщение {message_id}",
            }
            for message_id in range(1, 37)
        ]
        self.plugin._review_selected_message({
            "account": 7,
            "dialog_id": -100123,
            "message_id": 31,
            "messages": rows,
        })
        badge = self.wait_for_badge(7, -100123, 31)
        self.assertEqual(badge.message_id, 31)
        context, target = self.inference_calls[0]
        self.assertEqual(target, 31)
        self.assertEqual(len(context), 36)

    def test_manual_history_without_native_snapshot_does_nothing(self):
        self.toggle_to_all()
        self.plugin._review_selected_message({
            "account": 7,
            "dialog_id": -100123,
            "message_id": 31,
        })
        self.assertFalse(self.inference_done.is_set())
        self.assertEqual(self.inference_calls, [])

    def test_chat_menu_loaded_history_is_explicit_and_batches_all_loaded_targets(self):
        menu = next(item for item in self.plugin.menu_items
                    if item.item_id == "brilliant.review_loaded_history")
        self.assertEqual(menu.menu_type, FakeMenuItemType.CHAT_ACTION_MENU)
        rows = [
            {"id": idx, "dialog_id": -100123, "author": "Тест", "text": f"Реплика {idx}"}
            for idx in range(1, 46)
        ]
        calls, pending = [], []

        def fake_review(account, peer, messages, targets, *, user_confirmed):
            self.assertEqual((account, peer, user_confirmed), ("7", "-100123", True))
            self.assertEqual([message.id for message in messages], list(range(1, 46)))
            calls.append(list(targets))
            future = Future()
            pending.append(future)
            return [future]

        with mock.patch.object(self.plugin._controller, "review_history", side_effect=fake_review):
            menu.on_click({"account": 7, "dialog_id": -100123, "messages": rows})
            self.assertEqual(calls, [])  # off by default, even with loaded text
            self.toggle_to_all()
            menu.on_click({"account": 8, "dialog_id": -100123, "messages": rows})
            self.assertEqual(calls, [])  # opt-in belongs to an exact account
            menu.on_click({"account": 7, "dialog_id": -100123, "messages": rows})
            self.assertEqual(calls, [list(range(1, 21))])
            pending[0].set_result(object())
            self.assertEqual(calls[1], list(range(21, 41)))
            pending[1].set_result(object())
            self.assertEqual(calls[2], list(range(41, 46)))
            pending[2].set_result(object())
            self.assertFalse(self.plugin._history_runs)
            self.assertEqual(self.plugin._controller._texts[("7", "-100123")][-1].id, 45)

    def test_loaded_history_stops_after_opt_out_and_rejects_cross_chat_rows(self):
        self.toggle_to_all()
        rows = [
            {"id": idx, "dialog_id": -100123, "author": "Тест", "text": "Синтетика"}
            for idx in range(1, 45)
        ]
        rows.append({"id": 45, "dialog_id": -333, "text": "Другой чат"})
        future = Future()
        calls = []

        def fake_review(_account, _peer, messages, targets, *, user_confirmed):
            calls.append((list(targets), [msg.id for msg in messages]))
            return [future]

        with mock.patch.object(self.plugin._controller, "review_history", side_effect=fake_review):
            self.plugin._review_loaded_history({"account": 7, "dialog_id": -100123, "messages": rows})
            self.assertEqual(calls, [(list(range(1, 21)), list(range(1, 45)))])
            self.plugin._toggle_chat({"account": 7, "dialog_id": -100123})
            self.assertFalse(self.plugin._history_runs)
            future.set_result(None)
            self.assertEqual(len(calls), 1)
            self.assertEqual(self.plugin._controller.mode("7", "-100123"), "off")

    def test_history_batch_does_not_wait_on_earlier_future_or_advance_early(self):
        self.toggle_to_all()
        rows = [{"id": idx, "dialog_id": -100123, "author": "Тест", "text": "Синтетика"}
                for idx in range(1, 23)]
        first, last = Future(), Future()
        batches = []
        def fake_review(_account, _peer, messages, targets, *, user_confirmed):
            batches.append(list(targets))
            return [first, last] if len(batches) == 1 else [Future()]
        with mock.patch.object(self.plugin._controller, "review_history", side_effect=fake_review):
            self.plugin._review_loaded_history({"account": 7, "dialog_id": -100123, "messages": rows})
            # The final target may already be pending before the history job.
            # Its callback must return without waiting on the first target.
            last.set_result(object())
            self.assertEqual(len(batches), 1)
            first.set_result(object())
            self.assertEqual(batches, [list(range(1, 21)), [21, 22]])

    def test_repeat_history_action_cancels_without_resubmission(self):
        self.toggle_to_all()
        rows = [{"id": idx, "dialog_id": -100123, "author": "fixture", "text": "fixture"}
                for idx in range(1, 23)]
        future = Future()
        context = {"account": 7, "dialog_id": -100123, "messages": rows}
        with mock.patch.object(self.plugin._controller, "review_history", return_value=[future]) as review:
            self.plugin._review_loaded_history(context)
            self.plugin._review_loaded_history(context)
            self.assertFalse(self.plugin._history_runs)
            future.set_result(object())
            self.assertEqual(review.call_count, 1)
            self.assertEqual(self.plugin._controller.mode("7", "-100123"), "all")

    def test_history_mode_change_invalidates_queued_batch_continuation(self):
        self.plugin._toggle_chat({"account": 7, "dialog_id": -100123})
        callbacks = []
        self.fake_native.run_on_main = lambda callback, delay=0: callbacks.append(callback)
        rows = [{"id": idx, "dialog_id": -100123, "author": "Тест", "text": "Синтетика"}
                for idx in range(1, 23)]
        future = Future()
        with mock.patch.object(self.plugin._controller, "review_history", return_value=[future]) as review:
            self.plugin._review_loaded_history({"account": 7, "dialog_id": -100123, "messages": rows})
            future.set_result(None)
            self.assertTrue(callbacks)
            self.plugin._toggle_chat({"account": 7, "dialog_id": -100123})
            self.assertFalse(self.plugin._history_runs)
            for callback in callbacks:
                callback()
            self.assertEqual(review.call_count, 1)

    def test_empty_edited_caption_invalidates_previously_published_badge(self):
        self.toggle_to_all()
        self.plugin.on_update_hook("brilliantNewMessage", 7, {
            "dialog_id": -100123, "id": 601, "author": "Тест", "text": "Синтетика",
        })
        self.wait_for_badge(7, -100123, 601)
        self.plugin.on_update_hook("brilliantMessageEdited", 7, {
            "dialog_id": -100123, "id": 601, "author": "Тест", "text": " ",
        })
        self.assertIsNone(self.plugin._controller.get_badge("7", "-100123", 601))
        self.assertIn(("badge", (7, -100123, 601, "", "")), self.bridge_calls)

    def test_malformed_snapshot_peer_does_not_fall_back_to_enabled_chat(self):
        self.assertIsNone(self.module._message_from_native("7", -100123, {
            "dialog_id": "invalid", "id": 601, "text": "Синтетика",
        }))

    def test_message_edit_event_updates_only_opted_in_chat(self):
        self.toggle_to_all()
        seen = []
        self.plugin._controller.on_edit = seen.append
        self.plugin.on_update_hook(
            "brilliantMessageEdited",
            7,
            {
                "dialog_id": -100123,
                "id": 701,
                "sender_id": 17,
                "author": "Участник",
                "date": "2026-12-11",
                "text": "Исправленный синтетический текст",
            },
        )
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].id, 701)

    def test_message_delete_event_is_scoped_to_opted_in_chat(self):
        self.toggle_to_all()
        seen = []
        self.plugin._controller.on_delete = lambda account, peer, message_id: seen.append(
            (account, peer, message_id)
        )
        self.plugin.on_update_hook(
            "brilliantMessageDeleted", 7,
            {"dialog_id": -100123, "id": 702},
        )
        self.assertEqual(seen, [("7", "-100123", 702)])

    def test_local_engine_rejects_non_loopback_endpoints_without_network(self):
        product = str(self.module.ROOT / "product")
        added_product_path = product not in sys.path
        if added_product_path:
            sys.path.insert(0, product)
        original = sys.modules.pop("brilliant_local_engine", None)
        try:
            local_engine = importlib.import_module("brilliant_local_engine")
            self.assertEqual(local_engine._loopback_endpoint("http://127.0.0.1:8080")[:2],
                             ("127.0.0.1", 8080))
            for endpoint in ("https://api.example.com", "http://192.168.1.10:8080",
                             "http://example.com:8080"):
                with self.subTest(endpoint=endpoint):
                    with self.assertRaises(ValueError):
                        local_engine._loopback_endpoint(endpoint)
        finally:
            sys.modules.pop("brilliant_local_engine", None)
            if original is not None:
                sys.modules["brilliant_local_engine"] = original
            if added_product_path:
                sys.path.remove(product)


if __name__ == "__main__":
    unittest.main()
