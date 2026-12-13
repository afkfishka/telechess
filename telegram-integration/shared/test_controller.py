"""Purely fictional tests; no Telegram account/app/network interactions."""
import threading
import time
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parent))
from controller import Badge, EmbeddedController, IntegrationError, Message


def item(i, *, account="owner1", chat="chat1", text="", author="Аня"):
    return Message(account, chat, i, author, text or f"Вымышленная реплика {i}?")


def answer(messages, target, stop):
    sender = next(m["who"] for m in messages if m["id"] == target)
    evidence = [m["id"] for m in messages if m["id"] != target][:1]
    return dict(target_message_id=target, author=sender, category="good",
                evidence_ids=evidence, explanation="Нейтральное описание видимой реплики.")


class IntegrationTests(unittest.TestCase):
    def test_optional_completed_cache_including_none_and_edit_invalidation(self):
        calls = []
        def infer(rows, target, stop):
            calls.append(target)
            result = answer(rows, target, stop)
            if target == 2:
                result.update(category="none", evidence_ids=[])
            return result
        controller = EmbeddedController(local_infer=infer, cooldown=0, reuse_completed=True)
        try:
            controller.set_mode("owner1", "chat1", "all")
            rows = [item(1), item(2)]
            for _ in range(2):
                results = [f.result(timeout=3) for f in controller.review_history(
                    "owner1", "chat1", rows, [1, 2], user_confirmed=True)]
                self.assertEqual([r.category for r in results], ["good", "none"])
            self.assertEqual(calls, [1, 2])
            self.assertIsNone(controller.get_badge("owner1", "chat1", 2))
            controller.cancel_pending("owner1", "chat1")
            self.assertIsNotNone(controller.get_badge("owner1", "chat1", 1))
            controller.on_edit(item(1, text="changed"))
            controller.review_history("owner1", "chat1", [item(1, text="changed"), item(2)],
                [1], user_confirmed=True)[0].result(timeout=3)
            self.assertEqual(calls, [1, 2, 1])
        finally:
            controller.close()

    def test_default_off_receives_no_content_or_inference(self):
        calls = []
        controller = EmbeddedController(local_infer=lambda *args: calls.append(args), cooldown=0)
        try:
            self.assertIsNone(controller.on_new_message(item(1)))
            self.assertEqual(controller._texts, {})
            self.assertFalse(calls)
            self.assertIsNone(controller.get_badge("owner1", "chat1", 1))
        finally:
            controller.close()

    def test_seed_only_after_consent_and_no_inference(self):
        observed = []
        controller = EmbeddedController(local_infer=lambda *args: observed.append(args), cooldown=0)
        try:
            recent = [item(1), item(2)]
            with self.assertRaises(IntegrationError):
                controller.seed_visible_context("owner1", "chat1", recent, user_confirmed=False)
            controller.set_mode("owner1", "chat1", "moments")
            self.assertEqual(controller.seed_visible_context(
                "owner1", "chat1", recent, user_confirmed=True), 2)
            self.assertEqual(observed, [])
            self.assertEqual([x.id for x in controller._texts[("owner1", "chat1")]], [1, 2])
        finally:
            controller.close()

    def test_enabled_all_analyzes_new_message_and_uses_exact_ids(self):
        redraws = []
        controller = EmbeddedController(local_infer=answer,
                                        repaint=lambda *args: redraws.append(args), cooldown=0)
        try:
            controller.set_mode("owner1", "chat1", "all")
            result = controller.on_new_message(item(44, text="Можем начать?"))
            badge = result.result(timeout=3)
            self.assertEqual(badge.category, "good")
            self.assertEqual(redraws, [("owner1", "chat1", 44)])
            self.assertEqual(controller.get_badge("owner1", "chat1", 44), badge)
            self.assertIsNone(controller.get_badge("owner2", "chat1", 44))
            self.assertIsNone(controller.get_badge("owner1", "chat2", 44))
            self.assertIsNone(controller.get_badge("owner1", "chat1", 45))
        finally:
            controller.close()

    def test_moments_mode_filters_and_throttles(self):
        count = []
        def fake(messages, target, stop):
            count.append(target)
            return answer(messages, target, stop)
        controller = EmbeddedController(local_infer=fake, cooldown=0, moment_spacing=5)
        try:
            controller.set_mode("owner1", "chat1", "moments")
            pending = []
            for i in range(1, 12):
                future = controller.on_new_message(item(i, text="спасибо!"))
                if future is not None:
                    pending.append(future)
            for future in pending:
                future.result(timeout=3)
            self.assertEqual(count, [1, 6, 11])
        finally:
            controller.close()

    def test_explicit_history_consent_and_chat_optin_required(self):
        controller = EmbeddedController(local_infer=answer, cooldown=0)
        try:
            history = [item(n) for n in range(1, 8)]
            with self.assertRaises(IntegrationError):
                controller.review_history("owner1", "chat1", history, [3], user_confirmed=False)
            with self.assertRaises(IntegrationError):
                controller.review_history("owner1", "chat1", history, [3], user_confirmed=True)
            controller.set_mode("owner1", "chat1", "moments")
            futures = controller.review_history("owner1", "chat1", history, [2, 5], user_confirmed=True)
            self.assertEqual([f.result(timeout=3).message_id for f in futures], [2, 5])
        finally:
            controller.close()

    def test_edit_and_delete_remove_badges_without_associating_wrong_sender(self):
        controller = EmbeddedController(local_infer=answer, cooldown=0)
        try:
            controller.set_mode("owner1", "chat1", "all")
            controller.on_new_message(item(1)).result(timeout=3)
            self.assertIsNotNone(controller.get_badge("owner1", "chat1", 1))
            controller.on_edit(item(1, text="Исправленный текст"))
            self.assertIsNone(controller.get_badge("owner1", "chat1", 1))
            controller.on_new_message(item(2)).result(timeout=3)
            controller.on_delete("owner1", "chat1", 2)
            self.assertIsNone(controller.get_badge("owner1", "chat1", 2))
        finally:
            controller.close()

    def test_switch_off_during_inference_discards_late_output(self):
        started = threading.Event()
        release = threading.Event()
        def blocked(messages, target, stop):
            started.set()
            release.wait(2)
            return answer(messages, target, stop)
        controller = EmbeddedController(local_infer=blocked, cooldown=0)
        try:
            controller.set_mode("owner1", "chat1", "all")
            future = controller.on_new_message(item(1))
            self.assertTrue(started.wait(1))
            controller.set_mode("owner1", "chat1", "off")
            release.set()
            self.assertIsNone(future.result(timeout=3))
            self.assertIsNone(controller.get_badge("owner1", "chat1", 1))
            self.assertNotIn(("owner1", "chat1"), controller._texts)
        finally:
            controller.close()

    def test_close_during_non_cooperative_inference_discards_late_output(self):
        started = threading.Event()
        release = threading.Event()
        redraws = []

        def ignores_cancel(messages, target, stop):
            started.set()
            release.wait(2)
            return answer(messages, target, stop)

        controller = EmbeddedController(local_infer=ignores_cancel,
                                        repaint=lambda *args: redraws.append(args), cooldown=0)
        controller.set_mode("owner1", "chat1", "all")
        future = controller.on_new_message(item(77))
        self.assertTrue(started.wait(1))
        controller.close()
        release.set()
        self.assertIsNone(future.result(timeout=3))
        self.assertIsNone(controller.get_badge("owner1", "chat1", 77))
        self.assertEqual(redraws, [])

    def test_close_cancels_pending_futures_without_mutating_live_iteration(self):
        started = threading.Event()
        release = threading.Event()
        def blocked(messages, target, stop):
            started.set()
            release.wait(3)
            return answer(messages, target, stop)
        controller = EmbeddedController(local_infer=blocked, cooldown=0)
        try:
            controller.set_mode("owner1", "chat1", "all")
            active = controller.on_new_message(item(1))
            self.assertTrue(started.wait(1))
            queued = [controller.on_new_message(item(n)) for n in range(2, 6)]
            controller.close()
            controller.close()
            self.assertTrue(all(future.cancelled() for future in queued))
            self.assertEqual(controller._pending, {})
            release.set()
            self.assertIsNone(active.result(timeout=3))
        finally:
            release.set()
            controller.close()

    def test_none_response_never_displays_badge(self):
        def no_result(messages, target, stop):
            result = answer(messages, target, stop)
            result["category"] = "none"
            result["evidence_ids"] = []
            return result
        controller = EmbeddedController(local_infer=no_result, cooldown=0)
        try:
            controller.set_mode("owner1", "chat1", "all")
            self.assertEqual(controller.on_new_message(item(1)).result(timeout=2).category, "none")
            self.assertIsNone(controller.get_badge("owner1", "chat1", 1))
        finally:
            controller.close()

    def test_invalid_model_id_author_evidence_or_json_rejected(self):
        for field, value in (("target_message_id", 999), ("author", "Other"),
                             ("evidence_ids", [999]), ("category", "outside")):
            def invalid(messages, target, stop):
                return {**answer(messages, target, stop), field: value}
            controller = EmbeddedController(local_infer=invalid, cooldown=0)
            try:
                controller.set_mode("owner1", "chat1", "all")
                with self.subTest(field=field), self.assertRaises(IntegrationError):
                    controller.on_new_message(item(1)).result(timeout=3)
            finally:
                controller.close()

    def test_context_limit_history_and_chat_binding(self):
        observed = []
        def capture(messages, target, stop):
            observed.append(messages)
            return answer(messages, target, stop)
        controller = EmbeddedController(local_infer=capture, cooldown=0)
        try:
            controller.set_mode("owner1", "chat1", "all")
            history = [item(n) for n in range(1, 120)]
            controller.review_history("owner1", "chat1", history, [80], user_confirmed=True)[0].result(timeout=3)
            self.assertEqual(len(observed[0]), 36)
            self.assertEqual(observed[0][0]["id"], 50)
            self.assertEqual(observed[0][-1]["id"], 85)
            wrong_chat = [item(5, chat="other")]
            with self.assertRaises(IntegrationError):
                controller.review_history("owner1", "chat1", wrong_chat, [5], user_confirmed=True)
        finally:
            controller.close()

    def test_no_auto_cloud_dependency_and_close_clears(self):
        controller = EmbeddedController(local_infer=answer, cooldown=0)
        controller.set_mode("owner1", "chat1", "all")
        controller.on_new_message(item(1)).result(timeout=3)
        controller.close()
        self.assertEqual(controller._badges, {})
        self.assertEqual(controller._texts, {})
        with self.assertRaises(IntegrationError):
            controller.on_new_message(item(2))


if __name__ == "__main__":
    unittest.main()
