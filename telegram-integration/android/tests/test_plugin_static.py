import ast
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "brilliant_conversation.plugin"


class PluginContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = PLUGIN.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)

    def test_exact_pinned_exteraless_and_sdk_versions(self):
        values = {
            node.targets[0].id: node.value.value
            for node in self.tree.body
            if isinstance(node, ast.Assign) and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Constant)
        }
        self.assertEqual(values["__id__"], "brilliant_conversation")
        self.assertEqual(values["__app_version__"], "==13.3.1")
        self.assertEqual(values["__sdk_version__"], "==1.4.6.5")

    def test_verified_chat_message_cell_surface_and_bounds(self):
        for marker in (
            '"org.telegram.ui.Cells.ChatMessageCell"', '"onDraw"',
            '"android.graphics.Canvas"', "cell.getMessageObject()",
            "cell.currentAccount", "message.getDialogId()", "message.getId()",
            "message.isOutOwner()", "cell.currentBackgroundDrawable",
            "drawable.getBounds()", "canvas.drawCircle",
        ):
            self.assertIn(marker, self.source)
        self.assertIn("center_x - radius < edge", self.source)
        self.assertIn("center_x + radius > width - edge", self.source)

    def test_hook_installs_only_after_explicit_opt_in_and_annotation(self):
        self.assertIn('get_setting("render_enabled", False)', self.source)
        self.assertIn("if not enabled or not self._annotations():", self.source)
        self.assertIn("self.hook_method(draw_method", self.source)
        self.assertIn("def _remove_hook(self):", self.source)
        self.assertIn("self.unhook_method(self._draw_unhook)", self.source)
        self.assertIn("self._remove_hook()", self.source)

    def test_annotations_and_chat_settings_are_account_scoped(self):
        self.assertIn('def _chat_key(account_id, dialog_id):', self.source)
        self.assertIn('def _annotation_key(account_id, dialog_id, message_id):', self.source)
        self.assertIn('"account_id": int(account_id)', self.source)
        self.assertIn("self._chat_enabled(account_id, dialog_id)", self.source)
        self.assertIn("cell.currentAccount", self.source)

    def test_update_receiver_is_registered_and_returns_hook_result(self):
        self.assertIn('self.add_hook("TL_updateNewMessage")', self.source)
        self.assertIn('self.add_hook("TL_updateEditMessage")', self.source)
        self.assertIn('text="БРИИИЛИАНТ: разобрать загруженную историю (до 100)"', self.source)
        self.assertIn("def _history_menu(self, context):", self.source)
        self.assertIn("def on_update_hook(self, update_name, account, update):", self.source)
        self.assertIn("return HookResult()", self.source)
        self.assertIn('if not parts or not self._chat_enabled(account, parts["dialog_id"]):', self.source)

    def test_message_text_is_read_only_after_chat_opt_in(self):
        update = self.source.index("def on_update_hook(")
        enabled_check = self.source.index('if not parts or not self._chat_enabled(account, parts["dialog_id"]):', update)
        text_read = self.source.index("_message_parts(raw_message, account, include_text=True)", update)
        self.assertLess(enabled_check, text_read)

    def test_history_snapshot_is_ui_thread_and_bounded(self):
        self.assertIn("HISTORY_LIMIT = 100", self.source)
        self.assertIn("def _analyze_loaded_history(", self.source)
        self.assertIn("def snapshot_visible_cells():", self.source)
        self.assertIn("run_on_ui_thread(snapshot_visible_cells)", self.source)
        self.assertIn('get_private_field(fragment, "chatListView")', self.source)
        self.assertIn("cell.getMessageObject()", self.source)
        self.assertIn("No history fetch was made", self.source)

    def test_manual_category_and_explanation_are_user_supplied(self):
        self.assertIn("def _show_manual_rating(", self.source)
        self.assertIn("def _show_explanation_input(", self.source)
        self.assertIn("editor.getText()", self.source)
        self.assertIn('"source": "manual"', self.source)
        self.assertIn("def _explanation_menu(", self.source)
        self.assertIn('if category == "none":', self.source)
        self.assertIn('annotations.pop(_annotation_key(account_id, dialog_id, message_id), None)', self.source)

    def test_no_network_or_token_or_message_send_surface(self):
        forbidden = (
            "import requests", "import urllib", "import socket", "https://",
            "access_token", "refresh_token", "send_message", "sendMedia",
            "TL_messages_sendMessage",
        )
        for marker in forbidden:
            self.assertNotIn(marker, self.source)

    def test_missing_gguf_never_creates_automatic_category(self):
        self.assertIn("GGUF inference provider is not packaged", self.source)
        self.assertIn('"category": None', self.source)
        self.assertIn('"state": "awaiting_local_model" if candidate else "not_selected"', self.source)
        self.assertIn("automatic chess scoring", self.source.lower())

    def test_plugin_unload_stops_worker_and_removes_hooks(self):
        unload = self.source.split("def on_plugin_unload(self):", 1)[1].split("\n    def ", 1)[0]
        self.assertIn("self._worker_stop.set()", unload)
        self.assertIn("self._remove_hook()", unload)


if __name__ == "__main__":
    unittest.main()
