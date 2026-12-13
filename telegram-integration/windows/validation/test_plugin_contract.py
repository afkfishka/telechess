"""Offline exDesktop host contract, including real shared-controller event flow.

No Telegram installation, account, network, local model process or OAuth is
used. Host SDK/native bridge and model outputs are synthetic stub objects.
"""
from __future__ import annotations

from contextlib import contextmanager
from concurrent.futures import Future
import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[3]
SHARED = ROOT / "telegram-integration" / "shared"
PLUGIN = ROOT / "telegram-integration" / "windows" / "brilliant_plugin.py"
sys.path.insert(0, str(SHARED))
import controller as core


def result(messages, target, _cancel):
    author = next(row["who"] for row in messages if row["id"] == target)
    evidence = next((row["id"] for row in messages if row["id"] != target), None)
    return {
        "target_message_id": target,
        "author": author,
        "category": "good",
        "evidence_ids": [] if evidence is None else [evidence],
        "explanation": "Вымышленная локальная оценка.",
    }


class FakeBasePlugin:
    def __init__(self):
        self.settings = {}
        self.items = {}

    def get_setting(self, key, default=None):
        return self.settings.get(key, default)

    def set_setting(self, key, value):
        self.settings[key] = value

    def add_menu_item(self, item):
        self.items[item.item_id] = item
        return item.item_id

    def remove_menu_item(self, key):
        self.items.pop(key, None)


class FakeNative(ModuleType):
    def __init__(self):
        super().__init__("_extera")
        self.calls = []
        self._event = threading.Event()
        self.toasts = []

    def set_brilliant_chat_enabled(self, *args):
        self.calls.append(("chat", args))
        return True

    def set_brilliant_badge(self, *args):
        self.calls.append(("badge", args))
        self._event.set()
        return True

    def clear_brilliant_badges(self, *args):
        self.calls.append(("clear", args))
        return True

    def run_on_main(self, callback, delay=0):
        callback()

    def toast(self, text):
        self.toasts.append(text)
        if text.startswith("Локальный анализ не выполнен"):
            self._event.set()
        return True


@contextmanager
def fake_host(infer=result):
    fake_sdk = ModuleType("base_plugin")
    fake_sdk.BasePlugin = FakeBasePlugin
    fake_sdk.MenuItemData = lambda menu_type, text, callback, **kwargs: SimpleNamespace(
        menu_type=menu_type, text=text, callback=callback, **kwargs)
    fake_sdk.MenuItemType = SimpleNamespace(CHAT_ACTION_MENU="CHAT", MESSAGE_CONTEXT_MENU="MESSAGE")
    native = FakeNative()
    with patch.dict(sys.modules, {"base_plugin": fake_sdk, "_extera": native,
                                  "brilliant_embedded_controller": core}), \
            patch.object(core, "local_backend", return_value=infer):
        spec = importlib.util.spec_from_file_location("brilliant_windows_plugin_under_test", PLUGIN)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        plugin = module.BrilliantPlugin()
        plugin.on_plugin_load()
        try:
            yield plugin, native
        finally:
            plugin.on_plugin_unload()


class TrapMessage(dict):
    def get(self, key, default=None):
        if key == "text":
            raise AssertionError("Reading message body before chat opt-in")
        return super().get(key, default)


class WindowsPluginTests(unittest.TestCase):
    def test_new_chat_defaults_off_without_reading_message_content(self):
        with fake_host() as (plugin, native):
            plugin.on_update_hook("brilliantNewMessage", 0, TrapMessage(dialog_id=444, id=1))
            self.assertEqual(native.calls, [])
            self.assertEqual(plugin._controller._texts, {})

    def test_real_shared_controller_produces_native_badge_after_optin(self):
        with fake_host() as (plugin, native):
            plugin._toggle_chat({"account": 0, "dialog_id": 444})
            self.assertEqual(plugin._controller.mode("0", "444"), "moments")
            plugin.on_update_hook("brilliantNewMessage", 0, {
                "dialog_id": 444, "id": 88, "sender_id": "fictional-a",
                "text": "Спасибо!", "date": "2026-01-01",
            })
            self.assertTrue(native._event.wait(3), "model completion must repaint the native cell")
            badge_calls = [args for name, args in native.calls if name == "badge"]
            self.assertTrue(badge_calls)
            self.assertEqual(badge_calls[-1][:3], (0, 444, 88))
            self.assertEqual(badge_calls[-1][3], "good")

    def test_native_seed_context_then_new_message_uses_prior_dialog(self):
        contexts = []
        def capture(messages, target, stop):
            contexts.append([dict(item) for item in messages])
            return result(messages, target, stop)
        with fake_host(infer=capture) as (plugin, native):
            plugin._toggle_chat({"account": 0, "dialog_id": 444})
            plugin.on_update_hook("brilliantSeedContext", 0, {
                "dialog_id": 444,
                "messages": [
                    {"id": 80, "author": "fictional-a", "text": "Увидимся завтра?"},
                    {"id": 81, "author": "fictional-b", "text": "Да, к четырём."},
                ],
            })
            self.assertEqual(contexts, [], "seeding is only memory; no hidden history inference")
            plugin.on_update_hook("brilliantNewMessage", 0, {
                "dialog_id": 444, "id": 82, "author": "fictional-a", "text": "Хорошо, спасибо!",
            })
            self.assertTrue(native._event.wait(3))
            self.assertEqual([x["id"] for x in contexts[0]], [80, 81, 82])

    def test_generic_upstream_event_never_enters_brilliant_inference(self):
        with fake_host() as (plugin, native):
            plugin._toggle_chat({"account": 0, "dialog_id": 444})
            plugin.on_update_hook("updateNewMessage", 0, TrapMessage(dialog_id=444, id=1))
            self.assertEqual(plugin._controller._texts, {})
            self.assertFalse(any(name == "badge" for name, _ in native.calls))

    def test_other_account_same_chat_is_not_implicitly_enabled(self):
        with fake_host() as (plugin, native):
            plugin._toggle_chat({"account": 0, "dialog_id": 444})
            native.calls.clear()
            plugin.on_update_hook("brilliantNewMessage", 1, {
                "dialog_id": 444, "id": 88, "sender_id": "fictional-b", "text": "Привет!",
            })
            self.assertFalse(any(name == "badge" for name, _ in native.calls))
            self.assertIsNone(plugin._controller.get_badge("1", "444", 88))

    def test_multi_account_chat_menu_binding_does_not_fall_back_to_selected_account(self):
        with fake_host() as (plugin, native):
            plugin._toggle_chat({"account": 1, "dialog_id": 444})
            self.assertEqual(plugin._controller.mode("1", "444"), "moments")
            self.assertEqual(plugin._controller.mode("0", "444"), "off")
            self.assertIn(("chat", (1, 444, True)), native.calls)

    def test_edited_message_event_invalidates_old_badges_and_refreshes_context(self):
        with fake_host() as (plugin, native):
            plugin._toggle_chat({"account": 0, "dialog_id": 444})
            plugin._controller.set_mode("0", "444", "all")
            plugin.on_update_hook("brilliantNewMessage", 0, {
                "dialog_id": 444, "id": 88, "author": "fictional-a", "text": "Спасибо!",
            })
            self.assertTrue(native._event.wait(3))
            self.assertIsNotNone(plugin._controller.get_badge("0", "444", 88))
            native._event.clear()
            plugin.on_update_hook("brilliantMessageEdited", 0, {
                "dialog_id": 444, "id": 88, "author": "fictional-a", "text": "Исправленный текст",
            })
            self.assertIsNone(plugin._controller.get_badge("0", "444", 88))
            self.assertEqual(plugin._controller._texts[("0", "444")][-1].text, "Исправленный текст")
            self.assertIn(("badge", (0, 444, 88, "", "")), native.calls)

    def test_manual_old_message_does_not_read_text_when_chat_is_off(self):
        with fake_host() as (plugin, native):
            plugin._review_selected_message({
                "account": 0, "peer": 444, "message_id": 12,
                "messages": [TrapMessage(id=12, text="must not be read")],
            })
            self.assertEqual(plugin._controller._texts, {})
            self.assertFalse(any(name == "badge" for name, _ in native.calls))

    def test_backend_exception_is_generic_and_never_leaks_private_exception_text(self):
        def private_failure(messages, target, stop):
            raise RuntimeError("private quote: user text should not be shown")
        with fake_host(infer=private_failure) as (plugin, native):
            plugin._toggle_chat({"account": 0, "dialog_id": 444})
            native.toasts.clear()
            plugin._controller.set_mode("0", "444", "all")
            plugin.on_update_hook("brilliantNewMessage", 0, {
                "dialog_id": 444, "id": 90, "author": "fictional-a", "text": "Спасибо!",
            })
            self.assertTrue(native._event.wait(3))
            self.assertEqual(len(native.toasts), 1)
            self.assertNotIn("private quote", native.toasts[0])

    def test_cancelled_future_during_edit_or_unload_is_silent(self):
        with fake_host() as (plugin, native):
            cancelled = Future()
            cancelled.cancel()
            plugin._watch_future(cancelled)
            self.assertEqual(native.toasts, [])

    def test_local_backend_uses_loopback_model_catalog_without_importing_launcher(self):
        fake_engine = ModuleType("local_engine")
        observed = {}

        def fake_models(endpoint, path, **kwargs):
            observed["catalog"] = (endpoint, path, kwargs)
            return {"data": [{"id": "synthetic-local-model"}]}

        def fake_analyze(context, target, **kwargs):
            observed["analyze"] = (context, target, kwargs)
            return result(context, target, kwargs["cancel_event"])

        fake_engine._http_json = fake_models
        fake_engine.analyze_local = fake_analyze
        with patch.dict(sys.modules, {"local_engine": fake_engine, "model_launcher": None}):
            infer = core.local_backend("http://127.0.0.1:8080")
            answer_value = infer([{"id": 1, "who": "a", "text": "hi"}], 1, threading.Event())
        self.assertEqual(observed["catalog"][1], "/v1/models")
        self.assertEqual(observed["analyze"][2]["model"], "synthetic-local-model")
        self.assertEqual(answer_value["target_message_id"], 1)

    def test_installed_plugin_bootstraps_runtime_from_own_plugin_data_folder(self):
        release = PLUGIN.parent / "dist" / "brilliant_telegram_windows.plugin"
        if not release.is_file():
            self.skipTest("run build_plugin.py before installed-layout test")
        with tempfile.TemporaryDirectory() as temporary:
            fake_files = ModuleType("file_utils")
            fake_files.get_plugin_dir = lambda plugin_id=None: temporary
            fake_sdk = ModuleType("base_plugin")
            fake_sdk.BasePlugin = FakeBasePlugin
            fake_sdk.MenuItemData = lambda *args, **kwargs: SimpleNamespace(**kwargs)
            fake_sdk.MenuItemType = SimpleNamespace(CHAT_ACTION_MENU="CHAT", MESSAGE_CONTEXT_MENU="MESSAGE")
            previous_controller = sys.modules.pop("brilliant_embedded_controller", None)
            previous_path = list(sys.path)
            try:
                with patch.dict(sys.modules, {"file_utils": fake_files, "base_plugin": fake_sdk}):
                    loader = SourceFileLoader("brilliant_installed_layout_test", str(release))
                    spec = importlib.util.spec_from_loader(loader.name, loader)
                    module = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(module)
                    self.assertTrue(module.ROOT.samefile(Path(temporary) / "runtime"))
                    self.assertTrue((module.ROOT / "telegram-integration/shared/brilliant_embedded_controller.py").is_file())
                    self.assertTrue((module.ROOT / "product/brilliant_local_engine.py").is_file())
                    self.assertTrue((module.ROOT / "product/brilliant_app_core.py").is_file())
                    self.assertTrue(Path(sys.modules["brilliant_embedded_controller"].__file__).is_relative_to(module.ROOT))
            finally:
                sys.path[:] = previous_path
                sys.modules.pop("brilliant_embedded_controller", None)
                if previous_controller is not None:
                    sys.modules["brilliant_embedded_controller"] = previous_controller

    def test_stale_seed_or_new_message_event_is_not_processed_after_chat_off(self):
        with fake_host() as (plugin, native):
            plugin._toggle_chat({"account": 0, "dialog_id": 444})
            plugin._toggle_chat({"account": 0, "dialog_id": 444})
            plugin._toggle_chat({"account": 0, "dialog_id": 444})
            self.assertEqual(plugin._controller.mode("0", "444"), "off")
            plugin.on_update_hook("brilliantSeedContext", 0, {
                "dialog_id": 444, "messages": [TrapMessage(id=1, text="no")],
            })
            plugin.on_update_hook("brilliantNewMessage", 0, TrapMessage(dialog_id=444, id=2))
            self.assertEqual(plugin._controller._texts, {})

    def test_native_delete_event_clears_previously_visible_badge(self):
        with fake_host() as (plugin, native):
            plugin._toggle_chat({"account": 0, "dialog_id": 444})
            plugin.on_update_hook("brilliantNewMessage", 0, {
                "dialog_id": 444, "id": 88, "sender_id": "fictional-a", "text": "Спасибо!",
            })
            self.assertTrue(native._event.wait(3))
            self.assertIsNotNone(plugin._controller.get_badge("0", "444", 88))
            native._event.clear()
            plugin.on_update_hook("brilliantMessageDeleted", 0, {"dialog_id": 444, "id": 88})
            self.assertTrue(native._event.wait(3))
            self.assertIsNone(plugin._controller.get_badge("0", "444", 88))
            self.assertIn(("badge", (0, 444, 88, "", "")), native.calls)

    def test_manual_old_message_uses_only_explicit_native_context(self):
        with fake_host() as (plugin, native):
            plugin._toggle_chat({"account": 0, "dialog_id": 444})
            plugin._review_selected_message({
                "account": 0, "peer": 444, "message_id": 12,
                "messages": [
                    {"id": 10, "dialog_id": 444, "sender_id": "fictional-a", "text": "Начнём?"},
                    {"id": 11, "dialog_id": 444, "sender_id": "fictional-b", "text": "Да, готов."},
                    {"id": 12, "dialog_id": 444, "sender_id": "fictional-a", "text": "Отлично!"},
                ],
            })
            self.assertTrue(native._event.wait(3))
            badge_calls = [args for name, args in native.calls if name == "badge"]
            self.assertTrue(badge_calls, native.toasts)
            self.assertEqual(badge_calls[-1][:3], (0, 444, 12))
            self.assertIsNotNone(plugin._controller.get_badge("0", "444", 12))

    def test_unload_clears_native_badges_and_analyzed_context(self):
        with fake_host() as (plugin, native):
            plugin._toggle_chat({"account": 0, "dialog_id": 444})
            plugin.on_update_hook("brilliantNewMessage", 0, {
                "dialog_id": 444, "id": 99, "sender_id": "fictional", "text": "Встреча в пять?",
            })
            self.assertTrue(native._event.wait(3))
        self.assertIn(("clear", ()), native.calls)
        self.assertFalse(plugin._controller._texts)
        self.assertFalse(plugin._controller._badges)


if __name__ == "__main__":
    unittest.main()
