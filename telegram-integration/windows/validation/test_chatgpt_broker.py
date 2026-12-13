"""Cloud-specific safety regressions: no real OAuth, Telegram or OpenAI traffic."""
from __future__ import annotations

from contextlib import nullcontext
import importlib.util
import json
from pathlib import Path
import sys
import threading
import time
import types
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "chatgpt_broker.py"


class BrokerTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.session = {"access_token": "fixture-token", "sub": "fixture-sub", "client_id": "fixture-client"}
        self.siwc = types.ModuleType("siwc_windows")
        self.siwc.API_ROOT = "https://api.openai.com/v1"
        self.siwc.REQUEST_LOCK = "fixture-lock"
        self.siwc.LEDGER_LOCK = "fixture-ledger"
        self.siwc.MAX_ATTEMPTS_PER_DAY = 8
        self.siwc.MIN_ATTEMPT_SPACING_SECONDS = 30
        self.siwc._read_ledger_unlocked = lambda: {"entries": []}
        self.siwc.SIWCError = type("SIWCError", (RuntimeError,), {})
        self.siwc.UnknownResponseOutcome = type("UnknownResponseOutcome", (self.siwc.SIWCError,), {
            "response_metadata": None})
        self.siwc.process_lock = lambda *a, **k: nullcontext()
        self.siwc.get_session_with_access = lambda: self.session.copy()
        self.siwc.account_fingerprint = lambda s: s["sub"]
        self.siwc.http_json = lambda url, **kw: {"models": [
            {"slug": "fixture", "display_name": "Fixture", "visibility": "list"},
            {"slug": "hidden", "visibility": "hidden"}]}
        self.siwc.begin_attempt = lambda case, model, session: self.calls.append(("attempt", case, model)) or "attempt"
        self.siwc.finish_attempt = lambda attempt, status, response=None: self.calls.append(("finish", status))
        self.siwc.response_request = self.success
        self.siwc.logout = lambda: self.calls.append(("logout",))
        spec = importlib.util.spec_from_file_location("brilliant_broker_fixture", SOURCE)
        self.module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"siwc_windows": self.siwc}):
            spec.loader.exec_module(self.module)
        self.broker = self.module.Broker()

    @staticmethod
    def rows():
        return [{"id": 9007199254740997, "who": "Private Name A", "text": "first"},
                {"id": 9007199254740998, "who": "Private Name B", "text": "second"},
                {"id": 9007199254740999, "who": "Private Name A", "text": "third"}]

    def success(self, payload, access, cancel):
        self.calls.append(("request", payload))
        context = json.loads(payload["input"][0]["content"])
        return json.dumps({"target_message_id": context["target_id"],
                           "author": context["target_author"], "category": "good",
                           "evidence_ids": [1], "explanation": "fixture"}), {"status": "completed"}

    def complete(self, command, args):
        job = self.broker.dispatch(command, args)["job"]
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            response = self.broker.dispatch("poll", {"job": job})
            if response["done"]:
                return response
            time.sleep(.005)
        self.fail("job did not finish")

    def arm(self):
        self.assertEqual(self.complete("connect", {})["models"], [{"slug": "fixture", "name": "Fixture"}])
        return self.broker.dispatch("arm", {
            "model": "fixture", "confirm": True, "credits_disabled": True})["grant"]

    def test_denies_cloud_before_explicit_grant_and_credit_attestation(self):
        with self.assertRaises(self.module.CloudError):
            self.broker.dispatch("infer", {"messages": self.rows(), "target": 9007199254740998})
        self.complete("connect", {})
        for args in ({"model": "fixture", "confirm": True}, {"model": "fixture", "credits_disabled": True},
                     {"model": "hidden", "confirm": True, "credits_disabled": True}):
            with self.assertRaises(self.module.CloudError):
                self.broker.dispatch("arm", args)
        self.assertFalse(self.calls)

    def test_cancel_before_registration_never_submits(self):
        grant = self.arm()
        job = "cancel-before-registration-12345"
        self.broker.dispatch("cancel", {"job": job})
        with self.assertRaisesRegex(self.module.CloudError, "cancelled"):
            self.broker.dispatch("infer", {"grant": grant, "job_id": job,
                "messages": self.rows(), "target": 9007199254740998})
        self.assertFalse(self.calls)
        self.assertEqual(self.broker.dispatch("status", {})["started"], 0)

    def test_daily_budget_rejection_is_specific_and_not_a_provider_call(self):
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat()
        self.siwc._read_ledger_unlocked = lambda: {"entries": [
            {"at": now, "epoch": time.time()} for _ in range(8)]}
        result = self.complete("infer", {"grant": self.arm(), "messages": self.rows(),
                                          "target": 9007199254740998})
        self.assertEqual(result["error"], "daily_safety_limit")
        self.assertFalse(self.calls)
        self.assertFalse(self.broker.dispatch("status", {})["armed"])

    def test_budget_wait_can_be_cancelled_before_submission(self):
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat()
        self.siwc._read_ledger_unlocked = lambda: {"entries": [
            {"at": now, "epoch": time.time()}]}
        cancel = threading.Event()
        timer = threading.Timer(.03, cancel.set)
        timer.start()
        try:
            with self.assertRaisesRegex(self.module.CloudError, "cancelled"):
                self.module.wait_for_budget(cancel)
        finally:
            timer.cancel()
        self.assertFalse(self.calls)

    def test_logout_revokes_grant_and_clears_catalog(self):
        grant = self.arm()
        self.assertTrue(self.complete("logout", {})["ok"])
        self.assertEqual(self.calls, [("logout",)])
        self.assertFalse(self.broker.dispatch("status", {})["armed"])
        self.assertFalse(self.broker.catalog)
        with self.assertRaises(self.module.CloudError):
            self.broker.dispatch("infer", {"grant": grant, "messages": self.rows(),
                                            "target": 9007199254740998})

    def test_inference_only_sends_aliases_and_maps_exact_ids_back(self):
        grant = self.arm()
        result = self.complete("infer", {"grant": grant, "messages": self.rows(),
                                         "target": 9007199254740998})
        self.assertTrue(result["ok"])
        self.assertEqual(result["answer"]["target_message_id"], 9007199254740998)
        self.assertEqual(result["answer"]["author"], "Private Name B")
        self.assertEqual(result["answer"]["evidence_ids"], [9007199254740997])
        payload = next(c[1] for c in self.calls if c[0] == "request")
        serialized = json.dumps(payload)
        self.assertNotIn("Private Name", serialized)
        self.assertNotIn("900719925474", serialized)
        self.assertNotIn("fixture-token", serialized)
        self.assertIs(payload["store"], False)
        self.assertIs(payload["stream"], True)
        self.assertEqual(set(payload), {"model", "store", "stream", "instructions", "input"})
        context = json.loads(payload["input"][0]["content"])
        self.assertEqual(context["messages"][0]["who"], context["messages"][2]["who"])
        self.assertEqual(self.broker.dispatch("status", {})["validated"], 1)

    def test_account_change_revokes_and_never_submits(self):
        grant = self.arm()
        self.session["sub"] = "different-account"
        result = self.complete("infer", {"grant": grant, "messages": self.rows(),
                                         "target": 9007199254740998})
        self.assertEqual(result["error"], "account_changed")
        self.assertFalse(self.calls)
        self.assertFalse(self.broker.dispatch("status", {})["armed"])

    def test_provider_rejection_revokes_without_retries_or_private_error(self):
        def rejected(*args):
            raise self.siwc.SIWCError("ChatGPT HTTP 403: private provider detail")
        self.siwc.response_request = rejected
        grant = self.arm()
        result = self.complete("infer", {"grant": grant, "messages": self.rows(),
                                         "target": 9007199254740998})
        self.assertEqual(result["error"], "http_403")
        self.assertEqual(self.calls, [("attempt", "telegram-opt-in", "fixture"), ("finish", "failed")])
        self.assertNotIn("private", json.dumps(self.broker.dispatch("status", {})))
        with self.assertRaises(self.module.CloudError):
            self.broker.dispatch("infer", {"grant": grant, "messages": self.rows(),
                                           "target": 9007199254740998})

    def test_wrong_model_output_disarms(self):
        def bad(*args):
            return json.dumps({"category": "good"}), {"status": "completed"}
        self.siwc.response_request = bad
        result = self.complete("infer", {"grant": self.arm(), "messages": self.rows(),
                                         "target": 9007199254740998})
        self.assertFalse(result["ok"])
        self.assertFalse(self.broker.dispatch("status", {})["armed"])
        self.assertEqual(self.broker.dispatch("status", {})["validated"], 0)

    def test_disarm_invalidates_grant_and_no_old_grant_revival(self):
        old = self.arm()
        self.broker.dispatch("disarm", {"grant": old})
        new = self.broker.dispatch("arm", {"model": "fixture", "confirm": True,
                                           "credits_disabled": True})["grant"]
        self.assertNotEqual(old, new)
        self.broker.dispatch("disarm", {"grant": old})
        self.assertTrue(self.broker.dispatch("status", {})["armed"])
        with self.assertRaises(self.module.CloudError):
            self.broker.dispatch("infer", {"grant": old, "messages": self.rows(),
                                           "target": 9007199254740998})

    def test_cancelled_inference_does_not_publish_and_keeps_other_chat_grant(self):
        entered = threading.Event()
        def blocking(payload, access, cancel):
            entered.set()
            cancel.wait(2)
            return self.success(payload, access, cancel)
        self.siwc.response_request = blocking
        job = self.broker.dispatch("infer", {"grant": self.arm(), "messages": self.rows(),
                                             "target": 9007199254740998})["job"]
        self.assertTrue(entered.wait(1))
        self.broker.dispatch("cancel", {"job": job})
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            result = self.broker.dispatch("poll", {"job": job})
            if result["done"]:
                break
            time.sleep(.005)
        self.assertEqual(result["error"], "cancelled")
        self.assertNotIn("answer", result)
        self.assertTrue(self.broker.dispatch("status", {})["armed"])
        self.assertEqual(self.broker.dispatch("status", {})["cancelled"], 1)


if __name__ == "__main__":
    unittest.main()

