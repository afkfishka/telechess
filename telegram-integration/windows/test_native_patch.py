"""Static regression checks for the exDesktop native patch and plugin contract."""

import ast
import hashlib
import importlib.util
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parent
PATCH = (ROOT / "exdesktop-7.5.1.2-native.patch").read_text(encoding="utf-8")
HEADER = (ROOT / "brilliant_shared_controller.h").read_text(encoding="utf-8")
PLUGIN = (ROOT / "brilliant_plugin.py").read_text(encoding="utf-8")


class NativePatchTests(unittest.TestCase):
    def test_patch_targets_exact_desktop_host_files(self):
        for path in (
            "Telegram/SourceFiles/exd/exd_plugins.cpp",
            "Telegram/SourceFiles/exd/exd_plugins_ui.cpp",
            "Telegram/SourceFiles/exd/python/extera_host.py",
            "Telegram/SourceFiles/history/view/history_view_message.cpp",
            "Telegram/SourceFiles/data/data_session.cpp",
            "Telegram/SourceFiles/exd/exd_plugins.h",
        ):
            with self.subTest(path=path):
                self.assertIn(path, PATCH)

    def test_shared_badge_identity_is_account_peer_message(self):
        self.assertIn("using MessageKey = std::tuple<uint64, int64, int64>", HEADER)
        self.assertIn("badgeFor(", HEADER)
        self.assertIn("AccountIndexFor(not_null<HistoryItem*> item)", HEADER)
        self.assertIn("AccountIndexFor(not_null<PeerData*> peer)", HEADER)

    def test_real_bubble_draw_hit_test_hover_and_click_are_patched(self):
        for token in (
            "BrilliantBadgeRect", "BrilliantBadgeClickHandler", "customTooltipText",
            "pointState", "textState", "QToolTip::showText", "toHtmlEscaped",
            "hasRightLayout()",
        ):
            with self.subTest(token=token):
                self.assertIn(token, PATCH)

    def test_badges_use_reserved_footer_not_bubble_overlay(self):
        self.assertIn("kBrilliantBadgeLane = kBrilliantBadgeSize + 2 * kBrilliantBadgeGap", PATCH)
        self.assertIn("result += kBrilliantBadgeLane", PATCH)
        self.assertIn("elementHeight - kLane + kGap", PATCH)
        self.assertIn("y <= bubble.bottom()", PATCH)
        self.assertEqual(PATCH.count("BrilliantBadgeRect(g, hasRightLayout(), width(), height())"), 3)
        self.assertIn("badgeRect.isValid()", PATCH)
        self.assertNotIn("if (badge && !context.selected())", PATCH)

    def test_server_id_promotion_is_brilliant_only_and_server_gated(self):
        self.assertIn("IsClientMsgId(event.oldId) && IsServerMsgId(event.newId.msg)", PATCH)
        self.assertIn("Exd::Plugins::NotifyBrilliantNewMessage(item)", PATCH)
        helper = PATCH.split("+void NotifyBrilliantNewMessage(not_null<HistoryItem*> item) {", 1)[1]
        helper = helper.split("void NotifyMessageEdited", 1)[0]
        self.assertIn("!IsServerMsgId(item->id)", helper)
        self.assertIn("!item->isRegular() || item->isService()", helper)
        self.assertIn("registry.chatEnabled(account, brilliantDialog)", helper)
        self.assertNotIn("RememberLoginCode", helper)
        self.assertNotIn('u"updateNewMessage"_q', helper)
        self.assertIn("!session->data().exdIsDeleted(item->fullId())", PATCH)
        self.assertIn('result.insert(u"id"_q, QString::number(item->id.bare))', PATCH)
        self.assertIn('context.insert(u"message_id"_q, QString::number(messageId))', PATCH)

    def test_opt_in_gates_new_message_and_seed_events(self):
        self.assertIn("chatEnabled(", PATCH)
        self.assertIn('u"brilliantNewMessage"_q', PATCH)
        self.assertIn('u"brilliantSeedContext"_q', PATCH)
        self.assertIn("previousDisplayedInBlocks()", PATCH)
        self.assertIn("previous.size() < 29", PATCH)

    def test_edit_invalidation_is_emitted_after_native_edition(self):
        self.assertIn("NotifyMessageEdited(not_null<HistoryItem*>(existing))", PATCH)
        self.assertIn('u"brilliantMessageEdited"_q', PATCH)
        self.assertIn("void NotifyMessageEdited(not_null<HistoryItem*> item)", PATCH)
        self.assertIn("on_edit(message)", PLUGIN)

    def test_queued_events_are_bound_to_optin_generation(self):
        self.assertIn("chatGeneration(", HEADER)
        self.assertIn('u"optin_generation"_q', PATCH)
        self.assertIn("IsCurrentBrilliantEvent", PATCH)
        self.assertIn("registry.chatGeneration(account, dialog) == generation", PATCH)
        self.assertIn("if (!IsCurrentBrilliantEvent(event))", PATCH)
        self.assertIn("BrilliantOnMain([=]", PATCH)
        self.assertIn("BrilliantOnMain([]", PATCH)

    def test_native_gui_callbacks_never_wait_on_their_own_thread(self):
        helper = PATCH.split("+void BrilliantOnMain(Callback &&callback) {", 1)[1].split("+PyObject *NativeSetBrilliantBadge", 1)[0]
        self.assertIn("QThread::currentThread() == QCoreApplication::instance()->thread()", helper)
        self.assertIn("callback();", helper)
        self.assertIn("} else {", helper)
        self.assertIn("crl::on_main_sync(std::forward<Callback>(callback))", helper)
        self.assertEqual(PATCH.count("+\tBrilliantOnMain("), 3)
        self.assertNotIn("+\tcrl::on_main_sync([", PATCH)

    def test_delete_keeps_generic_host_hook_and_adds_optin_event(self):
        self.assertIn('u"updateDeleteMessages"_q', PATCH)
        self.assertIn('u"brilliantMessageDeleted"_q', PATCH)
        self.assertIn('HasUiHook(u"messages_deleted"_q)', PATCH)

    def test_retained_deleted_messages_are_invalidated_without_generic_duplicate(self):
        self.assertIn("const auto alreadyDeleted = exdIsDeleted(id)", PATCH)
        self.assertIn("Exd::Plugins::NotifyBrilliantMessageRemoved(item)", PATCH)
        helper = PATCH.split("+void NotifyBrilliantMessageRemoved(not_null<HistoryItem*> item) {", 1)[1]
        helper = helper.split("void NotifyMessageRemoved", 1)[0]
        self.assertIn("registry.setBadge(account, brilliantDialog, item->id.bare, QString(), QString())", helper)
        self.assertIn("hadBadge && owner.exdIsDeleted(item->fullId())", helper)
        self.assertIn('u"brilliantMessageDeleted"_q', helper)
        self.assertNotIn('u"updateDeleteMessages"_q', helper)
        self.assertIn("session->data().exdIsDeleted(item->fullId()) && !categoryValue.isEmpty()", PATCH)
        self.assertIn("session->data().exdIsDeleted(selected->fullId())", PATCH)
        self.assertIn("session->data().exdIsDeleted(message->fullId())", PATCH)

    def test_old_message_context_is_bounded_and_only_for_opted_in_chat(self):
        self.assertIn("captureContext", PATCH)
        self.assertIn("previous.size() < 30", PATCH)
        self.assertIn("following < 5", PATCH)
        self.assertIn('u"messages"_q, historyContext', PATCH)

    def test_account_is_bound_in_chat_and_message_menu_context(self):
        self.assertIn("AccountIndexFor(peer)", PATCH)
        self.assertIn("{ u\"account\"_q, account }", PATCH)
        self.assertIn("AccountIndexFor(item)", PATCH)
        self.assertIn("SessionForAccount", PATCH)

    def test_private_identity_preserves_native_peer_type_and_session(self):
        self.assertIn("peerIsUser(id) ? int64(id.value) : -int64(id.value)", HEADER)
        self.assertIn("peerIsChat(id) || peerIsChannel(id)", HEADER)
        self.assertIn("session->uniqueId() == account", HEADER)
        self.assertIn("std::pair<uint64, int64>", HEADER)
        self.assertIn("session->data().peerLoaded(peerId)", PATCH)
        self.assertIn('event.value(u"brilliant_account"_q).toString().toULongLong', PATCH)
        self.assertIn('args.get("brilliant_account", account)', PATCH)
        self.assertIn('context["account"] = context.pop("brilliant_account")', PATCH)
        self.assertIn('context["dialog_id"] = context.pop("brilliant_dialog")', PATCH)
        self.assertIn("with client_utils.hook_scope(account)", PATCH)
        self.assertIn('update.value(u"dialog_id"_q).toString().toLongLong(&dialogOk)', PATCH)
        self.assertIn("const auto current = accountOk && dialogOk && account != 0", PATCH)
        self.assertNotIn("double(brilliantDialog)", PATCH)
        self.assertNotIn("double(Exd::Brilliant::DialogKey(", PATCH)
        self.assertNotIn("BrilliantSessionForAccount(int(account))", PATCH)

    def test_loaded_history_is_click_gated_and_private_events_are_targeted(self):
        self.assertIn('id == u"brilliant.review_loaded_history"_q', PATCH)
        self.assertIn("chatEnabled(sessionId, brilliantDialog)", PATCH)
        self.assertIn("session->data().historyLoaded(peerId)", PATCH)
        self.assertIn("for (const auto &block : history->blocks)", PATCH)
        self.assertIn("for (const auto &view : block->messages)", PATCH)
        self.assertIn("registry.chatGeneration(sessionId, brilliantDialog) != menuGeneration", PATCH)
        self.assertIn("const auto selected = session->data().message(", PATCH)
        self.assertIn('record.id != "brilliant_telegram_windows" or not _perm(record.id, "messages.read")', PATCH)
        self.assertEqual(PATCH.count("+\tPy_BEGIN_ALLOW_THREADS"), 3)
        self.assertEqual(PATCH.count("+\tPy_END_ALLOW_THREADS"), 3)

    def test_plugin_ignores_generic_updates_before_reading_body(self):
        guard = PLUGIN.index("if update_name not in (")
        body_read = PLUGIN.index('text = update.get("text")')
        self.assertLess(guard, body_read)
        self.assertIn('"brilliantNewMessage"', PLUGIN)
        self.assertNotIn('elif update_name == "updateNewMessage"', PLUGIN)

    def test_plugin_permissions_are_minimal_and_no_cloud_or_process(self):
        self.assertIn('__permissions__ = ["messages.read"]', PLUGIN)
        self.assertNotIn("cloud_engine", PLUGIN)
        self.assertNotIn("subprocess", PLUGIN)
        self.assertNotIn("Popen", PLUGIN)
        self.assertNotIn("importlib", PLUGIN)
        self.assertNotIn("model_launcher", PLUGIN)
        self.assertIn('"http://127.0.0.1:8080"', PLUGIN)

    def test_off_and_unload_clear_native_badges(self):
        self.assertIn("set_brilliant_chat_enabled", PLUGIN)
        self.assertIn("clear_brilliant_badges", PLUGIN)
        self.assertIn("setChatEnabled", HEADER)
        self.assertIn("requestItemResize", PATCH)
        self.assertIn("requestItemRepaint", PATCH)

    def test_native_error_feedback_does_not_log_exception_or_message_text(self):
        self.assertIn('"toast"', PLUGIN)
        self.assertIn("self._notify_local_error()", PLUGIN)
        self.assertNotIn("logger.", PLUGIN)
        self.assertNotIn("print(", PLUGIN)

    def test_release_plugin_contains_allowlisted_embedded_runtime(self):
        release = ROOT / "dist" / "brilliant_telegram_windows.plugin"
        if not release.is_file():
            self.skipTest("run build_plugin.py to create the release artifact")
        text = release.read_text(encoding="utf-8")
        marker = "_RUNTIME_SOURCE = "
        self.assertIn(marker, text)
        tree = ast.parse(text)
        assignment = next(node for node in tree.body if isinstance(node, ast.Assign)
                          and any(isinstance(target, ast.Name) and target.id == "_RUNTIME_SOURCE"
                                  for target in node.targets))
        sources = ast.literal_eval(assignment.value)
        self.assertEqual(set(sources), {
            "telegram-integration/shared/brilliant_embedded_controller.py",
            "product/brilliant_local_engine.py",
            "product/brilliant_app_core.py",
        })
        self.assertIn("brilliant_local_engine", sources[
            "telegram-integration/shared/brilliant_embedded_controller.py"])
        self.assertIn("brilliant_app_core", sources["product/brilliant_local_engine.py"])
        self.assertNotIn("model_launcher", sources[
            "telegram-integration/shared/brilliant_embedded_controller.py"])
        placeholder = "_RUNTIME_SOURCE = {}"
        self.assertEqual(PLUGIN.count(placeholder), 1)
        self.assertEqual(text, PLUGIN.replace(placeholder, f"_RUNTIME_SOURCE = {sources!r}", 1))
        self.assertFalse((ROOT / "dist" / "brilliant_runtime.zip").exists())

    def test_release_build_is_deterministic(self):
        builder_path = ROOT / "build_plugin.py"
        spec = importlib.util.spec_from_file_location("brilliant_windows_builder_test", builder_path)
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        release = builder.build()
        first = hashlib.sha256(release.read_bytes()).digest()
        builder.build()
        second = hashlib.sha256(release.read_bytes()).digest()
        self.assertEqual(first, second)

    def test_staging_helper_does_not_modify_pristine_git_metadata(self):
        script = (ROOT / "apply_native_patch.ps1").read_text(encoding="utf-8")
        self.assertIn("git clone --shared --no-hardlinks --no-checkout", script)
        self.assertNotIn("git worktree add", script)
        self.assertIn("Refusing to overwrite existing staging directory", script)


if __name__ == "__main__":
    unittest.main()
