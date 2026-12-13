"""New regression tests for local usage accounting, rotation, and UI safety gates.

No OpenAI sign-in and no network calls. Temporary DPAPI files only.
"""
import contextlib
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
import siwc_windows as sw


class TemporaryPrivateState(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="brilliant-siwc-test-")
        base = Path(self.dir.name)
        self.overrides = [
            patch.object(sw, "STORAGE", base),
            patch.object(sw, "STATE_FILE", base / "host.json"),
            patch.object(sw, "SESSION_FILE", base / "session.dpapi"),
            patch.object(sw, "LEDGER_FILE", base / "ledger.dpapi"),
            patch.object(sw, "SESSION_LOCK", base / "session.lock"),
            patch.object(sw, "REQUEST_LOCK", base / "request.lock"),
            patch.object(sw, "LEDGER_LOCK", base / "ledger.lock"),
            patch.object(sw, "GUI_LOCK", base / "gui.lock"),
        ]
        for item in self.overrides:
            item.start()
        self.session = {
            "client_id": "oaiapp_synthetic",
            "sub": "made-up-subject",
            "email": "fictional@example.invalid",
            "access_token": "test-not-a-token",
            "refresh_token": "test-not-a-refresh",
            "scopes": list(sw.NEEDED_SCOPE),
            "expires_at": int(time.time()) + 3600,
            "earliest_refresh_at": None,
            "id_token": "made-up-id-token",
        }

    def tearDown(self):
        for item in reversed(self.overrides):
            item.stop()
        self.dir.cleanup()

    def test_usage_zero_and_dpapi_no_plaintext(self):
        snapshot = sw.ledger_snapshot()
        self.assertEqual(snapshot["attempts"], 0)
        self.assertEqual(snapshot["total_tokens_reports"], 0)
        key = sw.begin_attempt("v4-fake", "synthetic-model", self.session)
        self.assertTrue(sw.LEDGER_FILE.exists())
        raw = sw.LEDGER_FILE.read_bytes()
        self.assertNotIn(b"v4-fake", raw)
        self.assertNotIn(b"fictional@", raw)
        self.assertEqual(sw.ledger_snapshot()["in_progress"], 1)
        sw.finish_attempt(key, "completed", {
            "usage": {"input_tokens": 15, "output_tokens": 3, "total_tokens": 18}
        })
        snapshot = sw.ledger_snapshot()
        self.assertEqual(snapshot["attempts"], 1)
        self.assertEqual(snapshot["completed"], 1)
        self.assertEqual(snapshot["input_tokens"], 15)
        self.assertEqual(snapshot["output_tokens"], 3)
        self.assertEqual(snapshot["total_tokens"], 18)
        with self.assertRaises(sw.SIWCError):
            sw.finish_attempt(key, "completed")

    def test_missing_api_token_usage_never_inferred(self):
        key = sw.begin_attempt("v4-fake", "synthetic-model", self.session)
        sw.finish_attempt(key, "completed", {"status": "completed"})
        summary = sw.ledger_snapshot()
        self.assertEqual(summary["attempts"], 1)
        self.assertEqual(summary["total_tokens_reports"], 0)
        self.assertEqual(summary["total_tokens"], 0)

    def test_local_spacing_daily_limit_and_crash_count(self):
        key = sw.begin_attempt("v4-fake", "synthetic-model", self.session)
        self.assertEqual(sw.ledger_snapshot()["in_progress"], 1)  # crashed/unfinished request
        with self.assertRaisesRegex(sw.SIWCError, "spacing"):
            sw.begin_attempt("v4-other", "synthetic-model", self.session)
        with sw.process_lock(sw.LEDGER_LOCK):
            raw = sw._read_ledger_unlocked()
            today = datetime.now(timezone.utc).isoformat()
            for i in range(sw.MAX_ATTEMPTS_PER_DAY - 1):
                raw["entries"].append({"id": f"test{i}", "at": today,
                                       "epoch": 0, "status": "failed",
                                       "case_id": "v4-fake", "model": "synthetic"})
            sw._write_ledger_unlocked(raw)
        with self.assertRaisesRegex(sw.SIWCError, "attempts/day"):
            sw.begin_attempt("v4-other", "synthetic-model", self.session)

    def test_mock_successful_analysis_one_request_with_reported_usage(self):
        case_id = json.loads(sw.SOURCE.read_text(encoding="utf-8"))[0]["id"]
        _, expected = sw.build_synthetic_payload(case_id)
        answer = json.dumps({
            "target_message_id": expected["target_id"], "author": expected["author"],
            "category": "none", "evidence_ids": [], "explanation": "Данных недостаточно"
        }, ensure_ascii=False)
        with patch.object(sw, "get_session_with_access", return_value=self.session), \
             patch.object(sw, "discover_models", return_value=[{"slug": "synthetic-model"}]), \
             patch.object(sw, "response_request", return_value=(
                 answer, {"status": "completed", "usage": {
                     "input_tokens": 45, "output_tokens": 8, "total_tokens": 53
                 }}
             )) as provider, contextlib.redirect_stdout(io.StringIO()):
            sw.analyse(case_id, "synthetic-model", True, True)
        self.assertEqual(provider.call_count, 1)
        self.assertFalse(provider.call_args[0][0]["store"])
        self.assertTrue(provider.call_args[0][0]["stream"])
        self.assertEqual(sw.ledger_snapshot()["completed"], 1)
        self.assertEqual(sw.ledger_snapshot()["total_tokens"], 53)

    def test_no_consent_no_network_no_ledger(self):
        with patch.object(sw, "get_session_with_access") as never_auth, \
             patch.object(sw, "response_request") as never_send:
            with self.assertRaises(sw.SIWCError):
                sw.analyse("any", "any", False, False)
            with self.assertRaises(sw.SIWCError):
                sw.analyse("any", "any", True, False)
            never_auth.assert_not_called()
            never_send.assert_not_called()
        self.assertFalse(sw.LEDGER_FILE.exists())

    def test_cancelled_before_network_no_ledger(self):
        cancelled = threading.Event()
        cancelled.set()
        with patch.object(sw, "discover_models") as no_models:
            with self.assertRaisesRegex(sw.SIWCError, "cancelled"):
                sw.analyse("fake", "fake", True, True, cancel_event=cancelled)
            no_models.assert_not_called()
        self.assertFalse(sw.LEDGER_FILE.exists())

    def test_failed_network_counts_attempt_but_not_token_usage(self):
        case_id = json.loads(sw.SOURCE.read_text(encoding="utf-8"))[0]["id"]
        with patch.object(sw, "get_session_with_access", return_value=self.session), \
             patch.object(sw, "discover_models", return_value=[{"slug": "synthetic-model"}]), \
             patch.object(sw, "response_request", side_effect=sw.SIWCError("mock failure")), \
             contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(sw.SIWCError, "mock failure"):
                sw.analyse(case_id, "synthetic-model", True, True)
        self.assertEqual(sw.ledger_snapshot()["attempts"], 1)
        self.assertEqual(sw.ledger_snapshot()["failed"], 1)
        self.assertEqual(sw.ledger_snapshot()["total_tokens_reports"], 0)

    def test_refresh_rotation_checkpoint_and_account_preservation(self):
        original = dict(self.session)
        original["expires_at"] = int(time.time()) + 20
        sw.save_session(original)
        rotated = {
            "access_token": "next-access",
            "refresh_token": "next-refresh",
            "expires_in": 3600,
            "token_type": "Bearer",
            "scope": " ".join(original["scopes"]),
        }
        with patch.object(sw, "http_json", return_value=rotated) as request:
            result = sw.get_session_with_access()
        self.assertEqual(result["refresh_token"], "next-refresh")
        self.assertFalse(result["refresh_pending"])
        self.assertEqual(sw.read_session()["sub"], original["sub"])
        self.assertEqual(request.call_count, 1)
        self.assertEqual(request.call_args[1]["data"]["grant_type"], "refresh_token")
        self.assertEqual(request.call_args[1]["data"]["resource"], sw.API_ROOT)
        self.assertEqual(sw.get_session_with_access()["access_token"], "next-access")

    def test_rejected_refresh_disables_session_and_prevents_reuse(self):
        old = dict(self.session)
        old["expires_at"] = int(time.time()) - 1
        sw.save_session(old)
        with patch.object(sw, "http_json", side_effect=sw.SIWCError(
                "HTTP 400", status_code=400)):
            with self.assertRaisesRegex(sw.SIWCError, "rejected"):
                sw.get_session_with_access()
        current = sw.read_session()
        self.assertIsNone(current["refresh_token"])
        self.assertIsNone(current["access_token"])
        self.assertEqual(current["scopes"], [])

    def test_network_uncertain_refresh_fails_closed(self):
        old = dict(self.session)
        old["expires_at"] = int(time.time()) - 1
        sw.save_session(old)
        with patch.object(sw, "http_json", side_effect=sw.SIWCError("offline")):
            with self.assertRaisesRegex(sw.SIWCError, "uncertain"):
                sw.get_session_with_access()
        self.assertTrue(sw.read_session()["refresh_pending"])
        with self.assertRaisesRegex(sw.SIWCError, "Uncertain refresh-token rotation"):
            sw.get_session_with_access()

    def test_interrupted_refresh_never_reuses_old_still_live_access_token(self):
        s = dict(self.session)
        s["expires_at"] = int(time.time()) + 500
        s["refresh_pending"] = True
        sw.save_session(s)
        with patch.object(sw, "http_json") as no_requests:
            with self.assertRaisesRegex(sw.SIWCError, "Uncertain refresh-token rotation"):
                sw.get_session_with_access()
            no_requests.assert_not_called()

    def test_logout_clears_tokens_without_remote_connection(self):
        sw.save_session(self.session)
        with patch.object(sw, "http_json", side_effect=sw.SIWCError("offline")), \
             contextlib.redirect_stdout(io.StringIO()):
            sw.logout()
        saved = sw.read_session()
        self.assertIsNone(saved["access_token"])
        self.assertIsNone(saved["refresh_token"])
        self.assertEqual(saved["sub"], self.session["sub"])
        self.assertEqual(saved["scopes"], [])

    def test_revoked_access_token_invalidates_only_matching_session(self):
        sw.save_session(self.session)
        sw.invalidate_access_token_if_current("other-token")
        self.assertEqual(sw.read_session()["access_token"], "test-not-a-token")
        sw.invalidate_access_token_if_current("test-not-a-token")
        self.assertIsNone(sw.read_session()["access_token"])
        with self.assertRaises(sw.SIWCError):
            sw.get_session_with_access()

    def test_interprocess_mutex_refuses_second_holder(self):
        with sw.process_lock(sw.GUI_LOCK, timeout=1):
            with self.assertRaisesRegex(sw.SIWCError, "Another process"):
                with sw.process_lock(sw.GUI_LOCK, timeout=0.15):
                    self.fail("An exclusive GUI lock cannot be acquired twice")


if __name__ == "__main__":
    unittest.main()
