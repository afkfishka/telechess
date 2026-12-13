"""No live network: consent, preview digest, single request and usage checks."""
import contextlib
import io
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cloud-research" / "windows-siwc"))
import cloud_engine as c
import siwc_windows as api


MESSAGES = [
    {"id": 11, "author": "А", "text": "Ты купил билеты?"},
    {"id": 12, "author": "Б", "text": "Да, держи подтверждение."},
    {"id": 13, "author": "А", "text": "Спасибо!"},
]


class FakeContext:
    def __enter__(self):
        return self
    def __exit__(self, *_):
        return False


class CloudTests(unittest.TestCase):
    def test_preview_keeps_exact_messages_and_store_false(self):
        payload, context, token = c.build_preview(MESSAGES, 12)
        self.assertFalse(payload["store"])
        self.assertTrue(payload["stream"])
        self.assertIn("Ты купил билеты", payload["input"][0]["content"])
        self.assertEqual(len(token), 64)
        self.assertEqual(len(context), 3)

    def test_no_consent_or_preview_mismatch_never_reaches_network(self):
        _, _, digest = c.build_preview(MESSAGES, 12)
        with patch.object(api, "discover_models") as spy:
            cases = [
                dict(explicit_user_consent=False, no_paid_credits_confirmed=True,
                     chat_enabled=True, preview_fingerprint=digest),
                dict(explicit_user_consent=True, no_paid_credits_confirmed=False,
                     chat_enabled=True, preview_fingerprint=digest),
                dict(explicit_user_consent=True, no_paid_credits_confirmed=True,
                     chat_enabled=False, preview_fingerprint=digest),
                dict(explicit_user_consent=True, no_paid_credits_confirmed=True,
                     chat_enabled=True, preview_fingerprint="stale"),
            ]
            for args in cases:
                with self.assertRaises(c.CloudConsentError):
                    c.cloud_review(MESSAGES, 12, "fake-model", **args)
            spy.assert_not_called()

    def test_cancel_before_network(self):
        _, _, digest = c.build_preview(MESSAGES, 12)
        stop = threading.Event()
        stop.set()
        with patch.object(api, "discover_models") as spy:
            with self.assertRaises(c.CloudConsentError):
                c.cloud_review(MESSAGES, 12, "fake-model", preview_fingerprint=digest,
                               explicit_user_consent=True, no_paid_credits_confirmed=True,
                               chat_enabled=True, cancel_event=stop)
        spy.assert_not_called()

    def test_one_mock_provider_response_and_real_usage(self):
        _, _, digest = c.build_preview(MESSAGES, 12)
        response = json.dumps(dict(target_message_id=12, author="Б", category="good",
                                   evidence_ids=[11, 13], explanation="Ответил на вопрос."))
        with patch.object(api, "process_lock", return_value=FakeContext()), \
             patch.object(api, "discover_models", return_value=[{"slug": "fake-model"}]), \
             patch.object(api, "get_session_with_access", return_value={"access_token": "offline-placeholder"}), \
             patch.object(api, "begin_attempt", return_value="mock-id") as start, \
             patch.object(api, "finish_attempt") as end, \
             patch.object(api, "response_request", return_value=(response, {
                 "status": "completed", "usage": {"total_tokens": 30}})) as send:
            result, usage = c.cloud_review(MESSAGES, 12, "fake-model", preview_fingerprint=digest,
                              explicit_user_consent=True, no_paid_credits_confirmed=True,
                              chat_enabled=True)
        self.assertEqual(send.call_count, 1)
        self.assertEqual(result["category"], "good")
        self.assertEqual(usage, {"total_tokens": 30})
        self.assertEqual(start.call_count, 1)
        self.assertEqual(end.call_count, 1)
        self.assertEqual(end.call_args.args[1], "completed")


if __name__ == "__main__":
    unittest.main()
