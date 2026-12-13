"""Independent, offline security regressions for the Windows SIWC client.

Run only this module: .venv\\Scripts\\python.exe -m unittest -v test_security_edges.py
No browser, OAuth sign-in, provider request, local credentials or frozen corpus.
Failing security assertions are intentional evidence for the owning developer.
"""

from __future__ import annotations

import copy
import io
import json
import queue
import sys
import threading
import time
import unittest
import urllib.error
from contextlib import nullcontext, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import siwc_windows as sw


NOW = 1_900_000_000
CLIENT = "oaiapp_offline_test"
SCOPES = sorted(sw.NEEDED_SCOPE | {"openid"})


class OfflineCase(unittest.TestCase):
    """Deny external activity and disk writes unless a test explicitly mocks it."""

    def setUp(self):
        for target in (
            patch.object(sw.urllib.request, "urlopen", side_effect=AssertionError("LIVE NETWORK FORBIDDEN")),
            patch.object(sw, "_open_request", side_effect=AssertionError("LIVE NETWORK FORBIDDEN")),
            patch.object(sw.webbrowser, "open", side_effect=AssertionError("LIVE BROWSER FORBIDDEN")),
            patch.object(sw, "windows_protect", side_effect=AssertionError("REAL DPAPI FORBIDDEN")),
            patch.object(sw, "_write_atomic", side_effect=AssertionError("REAL DISK WRITE FORBIDDEN")),
            patch.object(sw, "process_lock", side_effect=lambda *_args, **_kw: nullcontext()),
        ):
            target.start()
            self.addCleanup(target.stop)

    def session(self, **overrides):
        result = {
            "client_id": CLIENT,
            "sub": "account-A",
            "host_id": "urn:uuid:11111111-2222-4333-8444-555555555555",
            "access_token": "offline-access-A",
            "refresh_token": "offline-refresh-A",
            "id_token": "offline-id-A",
            "scopes": list(SCOPES),
            "expires_at": NOW - 60,
            "earliest_refresh_at": None,
        }
        result.update(overrides)
        return result


@unittest.skipUnless(sw.jwt is not None, "PyJWT[crypto] is required for offline JWT cases")
class JWTAttackTests(OfflineCase):
    @classmethod
    def setUpClass(cls):
        from cryptography.hazmat.primitives.asymmetric import rsa

        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.attacker_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def claims(self, **changes):
        now = int(time.time())
        result = {
            "iss": sw.AUTH_ROOT,
            "aud": CLIENT,
            "sub": "account-A",
            "exp": now + 600,
            "iat": now - 20,
            "nonce": "original-nonce",
        }
        result.update(changes)
        return result

    def token(self, claims=None, *, key=None, alg="RS256", kid="trusted"):
        key = self.key if key is None else key
        return sw.jwt.encode(claims or self.claims(), key, algorithm=alg, headers={"kid": kid})

    def verify(self, token, *, audience=CLIENT, nonce="original-nonce", subject=None,
               discovery=None):
        valid_discovery = {
            "issuer": sw.AUTH_ROOT,
            "jwks_uri": sw.AUTH_ROOT + "/.well-known/jwks.json",
        }
        public = self.key.public_key()

        class FakeJWKClient:
            def __init__(self, uri):
                if uri != valid_discovery["jwks_uri"]:
                    raise AssertionError("unexpected JWKS endpoint")

            def get_signing_key_from_jwt(self, value):
                if sw.jwt.get_unverified_header(value).get("kid") != "trusted":
                    raise sw.jwt.PyJWKClientError("unknown kid")
                return SimpleNamespace(key=public)

        with patch.object(sw, "http_json", return_value=discovery or valid_discovery), \
             patch.object(sw.jwt, "PyJWKClient", FakeJWKClient):
            return sw.validate_id_token(token, audience, nonce, subject)

    def test_valid_signed_claims_and_bound_account(self):
        self.assertEqual(self.verify(self.token(), subject="account-A")["sub"], "account-A")

    def test_forged_signature_is_rejected(self):
        with self.assertRaises(sw.SIWCError):
            self.verify(self.token(key=self.attacker_key))

    def test_alg_none_is_rejected(self):
        token = sw.jwt.encode(self.claims(), key="", algorithm="none", headers={"kid": "trusted"})
        with self.assertRaises(sw.SIWCError):
            self.verify(token)

    def test_algorithm_confusion_hs256_is_rejected(self):
        token = self.token(key="forged-shared-secret-for-tests-only-123", alg="HS256")
        with self.assertRaises(sw.SIWCError):
            self.verify(token)

    def test_unknown_kid_fails_closed(self):
        with self.assertRaises(sw.SIWCError):
            self.verify(self.token(kid="unknown-signing-key"))

    def test_wrong_issuer_claim_rejected(self):
        with self.assertRaises(sw.SIWCError):
            self.verify(self.token(self.claims(**{"iss": "https://evil.invalid"})))

    def test_wrong_discovery_issuer_rejected_before_jwks(self):
        with self.assertRaises(sw.SIWCError):
            self.verify(self.token(), discovery={
                "issuer": "https://evil.invalid", "jwks_uri": sw.AUTH_ROOT + "/keys",
            })

    def test_jwks_foreign_origin_rejected(self):
        with self.assertRaises(sw.SIWCError):
            self.verify(self.token(), discovery={
                "issuer": sw.AUTH_ROOT, "jwks_uri": "https://auth.openai.com.evil.invalid/keys",
            })

    def test_wrong_audience_rejected(self):
        with self.assertRaises(sw.SIWCError):
            self.verify(self.token(self.claims(aud="oaiapp_other")))

    def test_multiple_audiences_require_matching_authorized_party(self):
        claims = self.claims(aud=[CLIENT, "oaiapp_other"])
        with self.assertRaises(sw.SIWCError):
            self.verify(self.token(claims))
        claims["azp"] = "oaiapp_other"
        with self.assertRaises(sw.SIWCError):
            self.verify(self.token(claims))
        claims["azp"] = CLIENT
        self.assertEqual(self.verify(self.token(claims))["sub"], "account-A")

    def test_expired_token_outside_leeway_rejected(self):
        with self.assertRaises(sw.SIWCError):
            self.verify(self.token(self.claims(exp=int(time.time()) - 61)))

    def test_future_issued_at_rejected(self):
        with self.assertRaises(sw.SIWCError):
            self.verify(self.token(self.claims(iat=int(time.time()) + 3600)))

    def test_missing_required_claims_rejected(self):
        for name in ("exp", "aud", "sub", "iat", "iss"):
            with self.subTest(claim=name), self.assertRaises(sw.SIWCError):
                claims = self.claims()
                del claims[name]
                self.verify(self.token(claims))

    def test_nonce_mismatch_and_absence_rejected(self):
        for nonce_claim in ("bad-nonce", None):
            with self.subTest(nonce=nonce_claim), self.assertRaises(sw.SIWCError):
                claims = self.claims()
                if nonce_claim is None:
                    del claims["nonce"]
                else:
                    claims["nonce"] = nonce_claim
                self.verify(self.token(claims))

    def test_reauthentication_wrong_subject_rejected(self):
        with self.assertRaises(sw.SIWCError):
            self.verify(self.token(), subject="account-B")


class OAuthCallbackSecurityTests(OfflineCase):
    def handler(self, path, server):
        """Exercise the callback handler without opening a listening socket."""
        obj = object.__new__(sw.CallbackHandler)
        obj.path = path
        obj.server = server
        obj.wfile = io.BytesIO()
        obj.send_response = Mock()
        obj.send_error = Mock()
        obj.send_header = Mock()
        obj.end_headers = Mock()
        obj.do_GET()
        return obj

    def test_wrong_state_and_missing_state_rejected(self):
        for state in ("injected", ""):
            with self.subTest(state=state), self.assertRaises(sw.SIWCError):
                sw.evaluate_callback({"state": state, "code": "offline-code", "client_id": CLIENT},
                                     "expected-state", None)

    def test_mismatched_dynamic_client_registration_rejected(self):
        with self.assertRaises(sw.SIWCError):
            sw.evaluate_callback({"state": "s", "code": "offline-code", "client_id": "oaiapp_other"},
                                 "s", self.session())

    def test_non_issued_client_and_oversized_code_rejected(self):
        for callback in (
            {"state": "s", "code": "a", "client_id": "dynamic_agent_client"},
            {"state": "s", "code": "a", "client_id": "not-issued"},
            {"state": "s", "code": "x" * 5001, "client_id": CLIENT},
            {"state": "s", "client_id": CLIENT},
        ):
            with self.subTest(callback=tuple(callback)), self.assertRaises(sw.SIWCError):
                sw.evaluate_callback(callback, "s", None)

    def test_declined_callback_does_not_exchange_code(self):
        with patch.object(sw, "http_json") as http:
            with self.assertRaises(sw.SIWCError):
                sw.evaluate_callback({"state": "s", "error": "access_denied"}, "s", None)
            http.assert_not_called()

    def test_duplicate_query_parameters_do_not_become_valid_callback(self):
        server = SimpleNamespace(callback_queue=queue.Queue(maxsize=3), expected_state="s")
        handler = self.handler("/auth/callback?state=s&state=evil&code=offline&client_id=" + CLIENT,
                               server)
        self.assertNotIn(b"offline", handler.wfile.getvalue())
        handler.send_error.assert_called_once_with(400, "Invalid OAuth state")
        self.assertTrue(server.callback_queue.empty())

    def test_callback_html_does_not_reflect_code_or_state(self):
        server = SimpleNamespace(callback_queue=queue.Queue(maxsize=3), expected_state="secret-state")
        handler = self.handler("/auth/callback?state=secret-state&code=secret-code&client_id=" + CLIENT,
                               server)
        body = handler.wfile.getvalue()
        self.assertNotIn(b"secret-code", body)
        self.assertNotIn(b"secret-state", body)
        headers = [call.args for call in handler.send_header.call_args_list]
        self.assertIn(("Cache-Control", "no-store"), headers)
        self.assertIn(("Referrer-Policy", "no-referrer"), headers)

    def test_duplicate_callback_rejected_by_one_shot_listener(self):
        # A listener must not acknowledge two codes for the same OAuth transaction.
        server = SimpleNamespace(callback_queue=queue.Queue(maxsize=3), expected_state="s")
        first = self.handler("/auth/callback?state=s&code=first&client_id=" + CLIENT, server)
        second = self.handler("/auth/callback?state=s&code=second&client_id=" + CLIENT, server)
        first.send_response.assert_called_once_with(200)
        second.send_error.assert_called_once_with(429)
        self.assertEqual(server.callback_queue.qsize(), 1)

    def test_unknown_callback_path_does_not_queue(self):
        server = SimpleNamespace(callback_queue=queue.Queue(maxsize=3), expected_state="s")
        handler = self.handler("/unrelated?code=x&state=s", server)
        handler.send_error.assert_called_once_with(404)
        self.assertTrue(server.callback_queue.empty())

    def test_login_preserves_previous_account_on_mismatched_subject(self):
        fake_server = SimpleNamespace(
            server_port=45678,
            callback_queue=queue.Queue(maxsize=3),
            serve_forever=Mock(), shutdown=Mock(), server_close=Mock(),
        )
        fake_server.callback_queue.put_nowait({"state": "mock-state", "code": "mock-code",
                                               "client_id": CLIENT})
        token_response = {
            "id_token": "new-foreign-identity", "access_token": "offline-new-access",
            "refresh_token": "offline-new-refresh", "token_type": "Bearer",
            "scope": " ".join(SCOPES), "expires_in": 3600,
        }

        def verify(token, client_id, nonce, expected_sub):
            self.assertEqual((client_id, nonce, expected_sub), (CLIENT, "mock-nonce", "account-A"))
            raise sw.SIWCError("account mismatch")

        with patch.object(sw, "read_session", return_value=self.session()), \
             patch.object(sw, "host_id", return_value="urn:uuid:test-host"), \
             patch.object(sw, "HTTPServer", return_value=fake_server), \
             patch.object(sw.queue, "Queue", return_value=fake_server.callback_queue), \
             patch.object(sw.threading, "Thread") as thread, \
             patch.object(sw.secrets, "token_urlsafe", side_effect=["mock-state", "mock-nonce", "mock-verifier"]), \
             patch.object(sw.webbrowser, "open", return_value=True), \
             patch.object(sw, "http_json", return_value=token_response), \
             patch.object(sw, "validate_id_token", side_effect=verify), \
             patch.object(sw, "save_session") as save, redirect_stdout(io.StringIO()):
            with self.assertRaises(sw.SIWCError):
                sw.login()
            save.assert_not_called()
            thread.return_value.start.assert_called_once()
            fake_server.shutdown.assert_called_once()
            fake_server.server_close.assert_called_once()


class RefreshSecurityTests(OfflineCase):
    def test_valid_nonexpiring_session_does_not_refresh(self):
        existing = self.session(expires_at=NOW + 600)
        with patch.object(sw, "read_session", return_value=existing), \
             patch.object(sw.time, "time", return_value=NOW), \
             patch.object(sw, "http_json") as http:
            self.assertEqual(sw.get_session_with_access()["access_token"], "offline-access-A")
            http.assert_not_called()

    def test_missing_consent_refuses_existing_session_before_network(self):
        existing = self.session(scopes=["openid"], expires_at=NOW + 600)
        with patch.object(sw, "read_session", return_value=existing), \
             patch.object(sw, "http_json") as http:
            with self.assertRaises(sw.SIWCError):
                sw.get_session_with_access()
            http.assert_not_called()

    def test_missing_access_token_never_counts_as_authenticated(self):
        existing = self.session(access_token=None, expires_at=NOW + 600)
        with patch.object(sw, "read_session", return_value=existing), \
             patch.object(sw.time, "time", return_value=NOW), \
             patch.object(sw, "http_json") as http:
            with self.assertRaises(sw.SIWCError):
                sw.get_session_with_access()
            http.assert_not_called()

    def test_expired_no_refresh_token_fails_without_network(self):
        existing = self.session(refresh_token=None)
        with patch.object(sw, "read_session", return_value=existing), \
             patch.object(sw.time, "time", return_value=NOW), \
             patch.object(sw, "http_json") as http:
            with self.assertRaises(sw.SIWCError):
                sw.get_session_with_access()
            http.assert_not_called()

    def test_refresh_rotates_and_persists_both_tokens(self):
        existing = self.session()
        response = {
            "access_token": "offline-access-B", "refresh_token": "offline-refresh-B",
            "token_type": "Bearer", "expires_in": 900, "scope": " ".join(SCOPES),
        }
        persisted = []
        with patch.object(sw, "read_session", return_value=existing), \
             patch.object(sw.time, "time", return_value=NOW), \
             patch.object(sw, "http_json", return_value=response) as http, \
             patch.object(sw, "save_session", side_effect=lambda s: persisted.append(copy.deepcopy(s))) as save:
            result = sw.get_session_with_access()
            self.assertEqual(result["access_token"], "offline-access-B")
            self.assertEqual(result["refresh_token"], "offline-refresh-B")
            self.assertEqual(result["expires_at"], NOW + 900)
            self.assertEqual(result["sub"], "account-A")
            self.assertEqual(http.call_args.args[0], sw.TOKEN_URI)
            sent = http.call_args.kwargs["data"]
            self.assertEqual(sent["grant_type"], "refresh_token")
            self.assertEqual(sent["refresh_token"], "offline-refresh-A")
            self.assertEqual(sent["client_id"], CLIENT)
            self.assertEqual(save.call_count, 2)
            self.assertTrue(persisted[0]["refresh_pending"])
            self.assertFalse(persisted[1]["refresh_pending"])
            self.assertEqual(persisted[1]["refresh_token"], "offline-refresh-B")

    def test_refresh_missing_rotated_refresh_token_leaves_pending_checkpoint(self):
        with patch.object(sw, "read_session", return_value=self.session()), \
             patch.object(sw.time, "time", return_value=NOW), \
             patch.object(sw, "http_json", return_value={"access_token": "offline-access-B"}), \
             patch.object(sw, "save_session") as save:
            with self.assertRaises(sw.SIWCError):
                sw.get_session_with_access()
            save.assert_called_once()
            self.assertTrue(save.call_args.args[0]["refresh_pending"])

    def test_refresh_non_bearer_token_rejected_before_commit(self):
        response = {"access_token": "A", "refresh_token": "R", "token_type": "mac"}
        with patch.object(sw, "read_session", return_value=self.session()), \
             patch.object(sw.time, "time", return_value=NOW), \
             patch.object(sw, "http_json", return_value=response), \
             patch.object(sw, "save_session") as save:
            with self.assertRaises(sw.SIWCError):
                sw.get_session_with_access()
            save.assert_called_once()
            self.assertTrue(save.call_args.args[0]["refresh_pending"])

    def test_refresh_invalid_id_token_does_not_rebind_account(self):
        existing = self.session()
        response = {"access_token": "B", "refresh_token": "R", "id_token": "account-B-id"}

        def reject_id(token, client_id, nonce, expected_subject):
            self.assertEqual((client_id, nonce, expected_subject), (CLIENT, None, "account-A"))
            raise sw.SIWCError("Unexpected account")

        with patch.object(sw, "read_session", return_value=existing), \
             patch.object(sw.time, "time", return_value=NOW), \
             patch.object(sw, "http_json", return_value=response), \
             patch.object(sw, "validate_id_token", side_effect=reject_id), \
             patch.object(sw, "save_session") as save:
            with self.assertRaises(sw.SIWCError):
                sw.get_session_with_access()
            save.assert_called_once()
            self.assertTrue(save.call_args.args[0]["refresh_pending"])
            self.assertEqual(existing["refresh_token"], "offline-refresh-A")

    def test_ambiguous_network_refresh_failure_keeps_pending_checkpoint(self):
        existing = self.session()
        checkpoints = []
        with patch.object(sw, "read_session", return_value=existing), \
             patch.object(sw.time, "time", return_value=NOW), \
             patch.object(sw, "http_json", side_effect=sw.SIWCError("network uncertain")), \
             patch.object(sw, "save_session", side_effect=lambda s: checkpoints.append(copy.deepcopy(s))):
            with self.assertRaises(sw.SIWCError):
                sw.get_session_with_access()
        self.assertEqual(len(checkpoints), 1)
        self.assertTrue(checkpoints[0]["refresh_pending"])

    def test_refresh_rejected_credentials_are_cleared(self):
        existing = self.session()
        checkpoints = []
        with patch.object(sw, "read_session", return_value=existing), \
             patch.object(sw.time, "time", return_value=NOW), \
             patch.object(sw, "http_json", side_effect=sw.SIWCError("revoked", status_code=401)), \
             patch.object(sw, "save_session", side_effect=lambda s: checkpoints.append(copy.deepcopy(s))):
            with self.assertRaises(sw.SIWCError):
                sw.get_session_with_access()
        self.assertEqual(len(checkpoints), 2)
        self.assertTrue(checkpoints[0]["refresh_pending"])
        self.assertFalse(checkpoints[1]["refresh_pending"])
        self.assertIsNone(checkpoints[1]["access_token"])
        self.assertIsNone(checkpoints[1]["refresh_token"])
        self.assertEqual(checkpoints[1]["scopes"], [])

    def test_refresh_revoked_scope_is_saved_and_refused(self):
        response = {"access_token": "B", "refresh_token": "R",
                    "scope": "openid", "expires_in": 1000}
        with patch.object(sw, "read_session", return_value=self.session()), \
             patch.object(sw.time, "time", return_value=NOW), \
             patch.object(sw, "http_json", return_value=response), \
             patch.object(sw, "save_session") as save:
            with self.assertRaises(sw.SIWCError):
                sw.get_session_with_access()
            self.assertEqual(save.call_count, 2)
            self.assertEqual(save.call_args.args[0]["scopes"], ["openid"])

    def test_refresh_expiry_zero_or_negative_is_rejected(self):
        for expires_in in (0, -30):
            with self.subTest(expires_in=expires_in), \
                 patch.object(sw, "read_session", return_value=self.session()), \
                 patch.object(sw.time, "time", return_value=NOW), \
                 patch.object(sw, "http_json", return_value={
                     "access_token": "B", "refresh_token": "R", "expires_in": expires_in,
                 }), patch.object(sw, "save_session") as save:
                with self.assertRaises(sw.SIWCError):
                    sw.get_session_with_access()
                save.assert_called_once()
                self.assertTrue(save.call_args.args[0]["refresh_pending"])

    def test_earliest_refresh_future_does_not_spend_refresh_early(self):
        existing = self.session(expires_at=NOW + 30, earliest_refresh_at=NOW + 60)
        with patch.object(sw, "read_session", return_value=existing), \
             patch.object(sw.time, "time", return_value=NOW), \
             patch.object(sw, "http_json") as http:
            self.assertEqual(sw.get_session_with_access()["access_token"], "offline-access-A")
            http.assert_not_called()

    def test_expired_token_before_earliest_refresh_denied(self):
        existing = self.session(earliest_refresh_at=NOW + 60)
        with patch.object(sw, "read_session", return_value=existing), \
             patch.object(sw.time, "time", return_value=NOW), \
             patch.object(sw, "http_json") as http:
            with self.assertRaises(sw.SIWCError):
                sw.get_session_with_access()
            http.assert_not_called()

    def test_repeated_access_after_rotation_does_not_refresh_twice(self):
        holder = self.session()
        response = {"access_token": "B", "refresh_token": "R", "expires_in": 500}

        def read():
            return copy.deepcopy(holder)

        def save(value):
            holder.clear()
            holder.update(copy.deepcopy(value))

        with patch.object(sw, "read_session", side_effect=read), \
             patch.object(sw, "save_session", side_effect=save), \
             patch.object(sw.time, "time", return_value=NOW), \
             patch.object(sw, "http_json", return_value=response) as http:
            self.assertEqual(sw.get_session_with_access()["access_token"], "B")
            self.assertEqual(sw.get_session_with_access()["access_token"], "B")
            http.assert_called_once()

    def test_logout_clears_tokens_even_when_revoke_network_fails(self):
        holder = self.session(expires_at=NOW + 1000)
        with patch.object(sw, "read_session", return_value=holder), \
             patch.object(sw, "http_json", return_value={
                 "revocation_endpoint": sw.AUTH_ROOT + "/revoke",
             }), patch.object(sw, "_open_request", side_effect=urllib.error.URLError("offline")), \
             patch.object(sw, "save_session") as save, redirect_stdout(io.StringIO()):
            sw.logout()
            self.assertEqual(save.call_count, 1)
            scrubbed = save.call_args.args[0]
            for name in ("access_token", "refresh_token", "id_token"):
                self.assertIsNone(scrubbed[name])
            self.assertEqual(scrubbed["scopes"], [])
            self.assertEqual(scrubbed["sub"], "account-A")


class CloudConsentTests(OfflineCase):
    def test_no_consent_cannot_touch_models_or_responses(self):
        for confirmed, paid_disabled in ((False, False), (False, True), (True, False)):
            with self.subTest(consent=(confirmed, paid_disabled)), \
                 patch.object(sw, "discover_models") as models, \
                 patch.object(sw, "response_request") as send, \
                 patch.object(sw, "get_session_with_access") as access:
                with self.assertRaises(sw.SIWCError):
                    sw.analyse("offline-case", "offline-model", confirmed, paid_disabled)
                models.assert_not_called()
                send.assert_not_called()
                access.assert_not_called()

    def test_selected_model_must_be_account_authorized(self):
        with patch.object(sw, "discover_models", return_value=[{"slug": "allowed"}]), \
             patch.object(sw, "build_synthetic_payload", return_value=({"input": []}, {})), \
             patch.object(sw, "response_request") as send, \
             patch.object(sw, "get_session_with_access") as access:
            with self.assertRaises(sw.SIWCError):
                sw.analyse("offline-case", "unlisted", True, True)
            access.assert_not_called()
            send.assert_not_called()

    def test_single_explicit_request_sends_only_one_synthetic_payload(self):
        payload = {"model": None, "store": False, "stream": True,
                   "input": [{"role": "user", "content": "SYNTHETIC ONLY"}]}
        expected = {"target_id": 1, "author": "А", "evidence_ids": set()}
        parsed = {"target_message_id": 1, "author": "А", "category": "none",
                  "evidence_ids": [], "explanation": "test"}
        with patch.object(sw, "discover_models", return_value=[{"slug": "approved"}]), \
             patch.object(sw, "build_synthetic_payload", return_value=(payload, expected)), \
             patch.object(sw, "get_session_with_access", return_value={"access_token": "offline"}), \
             patch.object(sw, "begin_attempt", return_value="test-local-attempt"), \
             patch.object(sw, "finish_attempt") as finish, \
             patch.object(sw, "response_request", return_value=(json.dumps(parsed), {
                 "status": "completed",
             })) as send, patch.object(sw, "validate_inference", return_value=parsed), \
             redirect_stdout(io.StringIO()):
            sw.analyse("offline-case", "approved", True, True)
            send.assert_called_once()
            request_payload, token, cancel_event = send.call_args.args
            self.assertEqual(token, "offline")
            self.assertIsNone(cancel_event)
            self.assertEqual(request_payload["model"], "approved")
            self.assertFalse(request_payload["store"])
            self.assertTrue(request_payload["stream"])
            self.assertEqual(request_payload["input"][0]["content"], "SYNTHETIC ONLY")
            finish.assert_called_once()
            self.assertEqual(finish.call_args.args[1], "completed")

    def test_repeated_request_without_new_consent_does_not_resend(self):
        with patch.object(sw, "discover_models", return_value=[{"slug": "allowed"}]), \
             patch.object(sw, "response_request") as send:
            for _ in range(2):
                with self.assertRaises(sw.SIWCError):
                    sw.analyse("same-case", "allowed", False, True)
            send.assert_not_called()

    def test_identical_retries_must_not_implicitly_spend_twice(self):
        # A retried action with the same consent parameters needs replay control.
        payload = {"model": None, "store": False, "stream": True, "input": []}
        result = {"target_message_id": 1, "author": "А", "category": "none",
                  "evidence_ids": [], "explanation": "synthetic"}
        ledger = {"version": 1, "entries": []}
        with patch.object(sw, "discover_models", return_value=[{"slug": "approved"}]), \
             patch.object(sw, "build_synthetic_payload", return_value=(payload, {})), \
             patch.object(sw, "get_session_with_access", return_value=self.session()), \
             patch.object(sw, "_read_ledger_unlocked", return_value=ledger), \
             patch.object(sw, "_write_ledger_unlocked"), \
             patch.object(sw.time, "time", return_value=NOW), \
             patch.object(sw, "response_request", return_value=(json.dumps(result), {
                 "status": "completed",
             })) as send, patch.object(sw, "validate_inference", return_value=result), \
             redirect_stdout(io.StringIO()):
            sw.analyse("same-case", "approved", True, True)
            with self.assertRaises(sw.SIWCError):
                sw.analyse("same-case", "approved", True, True)
            self.assertEqual(send.call_count, 1, "identical retried send must require fresh authorization")


class SSETransportTests(OfflineCase):
    @staticmethod
    def stream(*events):
        return io.BytesIO(b"".join(b"data: " + json.dumps(event).encode("utf-8") + b"\n\n"
                                   for event in events))

    def test_failed_and_incomplete_provider_events_are_fatal(self):
        for kind in ("response.failed", "response.incomplete", "error"):
            with self.subTest(kind=kind), self.assertRaises(sw.SIWCError):
                sw.read_sse(self.stream({"type": kind, "response": {"error": {"code": "limit"}}}))

    def test_completion_noncompleted_status_rejected(self):
        with self.assertRaises(sw.SIWCError):
            sw.read_sse(self.stream({"type": "response.completed",
                                     "response": {"status": "incomplete"}}))

    def test_truncated_sse_and_bare_done_rejected(self):
        for stream in (io.BytesIO(b"data: [DONE]\n\n"),
                       self.stream({"type": "response.output_text.delta", "delta": "partial"}),
                       io.BytesIO(b"data: {\"type\":\"response.completed\"")):
            with self.subTest(payload=stream.getvalue()[:30]), self.assertRaises(sw.SIWCError):
                sw.read_sse(stream)

    def test_malformed_sse_json_and_invalid_delta_rejected(self):
        for stream in (io.BytesIO(b"data: not-json\n\n"),
                       self.stream({"type": "response.output_text.delta", "delta": ["not-string"]})):
            with self.subTest(payload=stream.getvalue()[:30]), self.assertRaises(sw.SIWCError):
                sw.read_sse(stream)

    def test_split_sse_and_completed_fallback(self):
        data = (b'data: {"type":"response.output_text.delta","delta":"abc"}\r\n\r\n'
                b'data: {"type":"response.completed","response":{"status":"completed"}}\n\n')
        self.assertEqual(sw.read_sse(io.BytesIO(data))[0], "abc")
        response = {"type": "response.completed", "response": {
            "status": "completed", "output": [{"content": [
                {"type": "output_text", "text": "fallback"},
            ]}],
        }}
        self.assertEqual(sw.read_sse(self.stream(response))[0], "fallback")

    def test_oversized_stream_delta_and_completed_fallback_rejected(self):
        with self.assertRaises(sw.SIWCError):
            sw.read_sse(self.stream({"type": "response.output_text.delta", "delta": "x" * (sw.MAX_OUTPUT + 1)}))
        with self.assertRaises(sw.SIWCError):
            sw.read_sse(self.stream({"type": "response.completed", "response": {
                "status": "completed", "output": [{"content": [{
                    "type": "output_text", "text": "x" * (sw.MAX_OUTPUT + 1),
                }]}],
            }}))

    def test_malformed_utf8_is_rejected_as_safe_public_error(self):
        with self.assertRaises(sw.SIWCError):
            sw.read_sse(io.BytesIO(b"data: \xff\n\n"))

    def test_response_request_rejects_unsupported_or_paid_payload_preflight(self):
        safe = {"store": False, "stream": True, "input": []}
        bad = [
            {**safe, "store": True}, {**safe, "stream": False},
            {**safe, "input": "raw-user-text"}, {**safe, "tools": [{"type": "web_search"}]},
            {**safe, "background": True}, {**safe, "temperature": 1},
        ]
        with patch.object(sw, "_open_request") as contact:
            for payload in bad:
                with self.subTest(payload=payload), self.assertRaises(sw.SIWCError):
                    sw.response_request(payload, "offline")
            contact.assert_not_called()

    def test_bearer_authorization_is_not_forwarded_across_redirects(self):
        request = sw.urllib.request.Request(
            sw.API_ROOT + "/responses",
            headers={"Authorization": "Bearer fake-offline-token"},
        )
        self.assertIsNone(sw._NoRedirects().redirect_request(
            request, None, 302, "redirect", {}, "https://attacker.invalid/collect",
        ))

    def test_pre_cancelled_response_request_does_not_contact_provider(self):
        cancel = threading.Event()
        cancel.set()
        with patch.object(sw, "_open_request") as contact:
            with self.assertRaises(sw.SIWCError):
                sw.response_request({"store": False, "stream": True, "input": []},
                                    "offline", cancel)
            contact.assert_not_called()

    def test_midstream_cancellation_raises_without_completion(self):
        cancel = threading.Event()

        class FakeStreamingResponse:
            def __iter__(self):
                yield b'data: {"type":"response.output_text.delta","delta":"part"}\n\n'
                cancel.set()
                yield b'data: {"type":"response.completed","response":{"status":"completed"}}\n\n'

        with self.assertRaises(sw.SIWCError):
            sw.read_sse(FakeStreamingResponse(), cancel)

    def test_no_unbounded_sse_heartbeat_without_completion(self):
        class NeverFinished:
            def __iter__(self):
                for _ in range(2000):
                    yield b":heartbeat\n\n"
                raise AssertionError("unbounded SSE iteration; no event/time guard")

        with self.assertRaises(sw.SIWCError):
            sw.read_sse(NeverFinished())

    def test_response_transport_always_closes_failed_stream(self):
        class FakeStream:
            headers = {"Content-Type": "text/event-stream; charset=utf-8"}

            def __init__(self):
                self.closed = False

            def __enter__(self):
                return self

            def __exit__(self, *_):
                self.closed = True

            def __iter__(self):
                return iter([b'data: {"type":"response.failed","response":{"error":{"code":"fail"}}}\n', b"\n"])

        fake = FakeStream()
        with patch.object(sw, "_open_request", return_value=fake) as urlopen:
            with self.assertRaises(sw.SIWCError):
                sw.response_request({"store": False, "stream": True, "input": []}, "fake-offline-access")
            self.assertTrue(fake.closed)
            request = urlopen.call_args.args[0]
            self.assertEqual(request.full_url, sw.API_ROOT + "/responses")
            self.assertEqual(request.get_header("Authorization"), "Bearer fake-offline-access")

    def test_rejects_non_sse_response_and_closes(self):
        class WrongContent:
            headers = {"Content-Type": "application/json"}

            def __init__(self): self.closed = False
            def __enter__(self): return self
            def __exit__(self, *_): self.closed = True

        fake = WrongContent()
        with patch.object(sw, "_open_request", return_value=fake):
            with self.assertRaises(sw.SIWCError):
                sw.response_request({"store": False, "stream": True, "input": []}, "offline")
        self.assertTrue(fake.closed)

    def test_http_errors_do_not_expose_auth_or_body(self):
        for code in (401, 403, 429, 500):
            with self.subTest(status=code):
                error = urllib.error.HTTPError(sw.API_ROOT + "/responses", code, "denied",
                                               None, io.BytesIO(b"secret-token-not-for-logs"))
                with patch.object(sw, "_open_request", side_effect=error), \
                     patch.object(sw, "invalidate_access_token_if_current") as invalidate:
                    with self.assertRaises(sw.SIWCError) as caught:
                        sw.response_request({"store": False, "stream": True, "input": []}, "secret-offline-token")
                    if code == 401:
                        invalidate.assert_called_once_with("secret-offline-token")
                    else:
                        invalidate.assert_not_called()
                self.assertNotIn("secret-offline-token", str(caught.exception))
                self.assertNotIn("secret-token-not-for-logs", str(caught.exception))


class AccountingLedgerSecurityTests(OfflineCase):
    @staticmethod
    def available():
        return all(hasattr(sw, name) for name in (
            "LEDGER_FILE", "account_fingerprint", "begin_attempt", "finish_attempt",
            "ledger_snapshot", "_read_ledger_unlocked", "_write_ledger_unlocked",
        ))

    def setUp(self):
        super().setUp()
        if not self.available():
            self.skipTest("Account ledger not yet available in current client")

    def test_account_fingerprint_binds_client_and_subject_without_identity_leak(self):
        first = sw.account_fingerprint(self.session())
        self.assertEqual(first, sw.account_fingerprint(self.session()))
        self.assertNotEqual(first, sw.account_fingerprint(self.session(sub="account-B")))
        self.assertNotEqual(first, sw.account_fingerprint(self.session(client_id="oaiapp_other")))
        self.assertNotIn("account-A", first)
        self.assertNotIn(CLIENT, first)

    def test_ledger_started_before_network_and_excludes_all_credentials(self):
        ledger = {"version": 1, "entries": []}
        with patch.object(sw, "_read_ledger_unlocked", return_value=ledger), \
             patch.object(sw, "_write_ledger_unlocked") as write, \
             patch.object(sw.time, "time", return_value=NOW):
            attempt_id = sw.begin_attempt("synthetic-case", "approved", self.session())
            self.assertEqual(len(attempt_id), 32)
            write.assert_called_once()
        body = json.dumps(ledger, ensure_ascii=False)
        self.assertEqual(ledger["entries"][0]["status"], "started")
        self.assertEqual(ledger["entries"][0]["account"], sw.account_fingerprint(self.session()))
        for secret in ("offline-access-A", "offline-refresh-A", "offline-id-A",
                       "account-A", CLIENT, "access_token", "refresh_token", "id_token"):
            self.assertNotIn(secret, body)

    def test_ledger_repeated_attempt_respects_spacing_limit(self):
        ledger = {"version": 1, "entries": []}
        with patch.object(sw, "_read_ledger_unlocked", return_value=ledger), \
             patch.object(sw, "_write_ledger_unlocked") as write, \
             patch.object(sw.time, "time", return_value=NOW):
            sw.begin_attempt("case", "model", self.session())
            with self.assertRaises(sw.SIWCError):
                sw.begin_attempt("case", "model", self.session())
            self.assertEqual(len(ledger["entries"]), 1)
            write.assert_called_once()

    def test_ledger_daily_safety_limit_fails_before_network(self):
        from datetime import datetime, timezone

        today = datetime.now(timezone.utc).isoformat()
        ledger = {"version": 1, "entries": [
            {"at": today, "epoch": NOW - 999, "status": "completed"}
            for _ in range(sw.MAX_ATTEMPTS_PER_DAY)
        ]}
        with patch.object(sw, "_read_ledger_unlocked", return_value=ledger), \
             patch.object(sw, "_write_ledger_unlocked") as write, \
             patch.object(sw.time, "time", return_value=NOW):
            with self.assertRaises(sw.SIWCError):
                sw.begin_attempt("case", "model", self.session())
            write.assert_not_called()

    def test_ledger_api_usage_only_and_exactly_once_finalize(self):
        ledger = {"version": 1, "entries": []}
        with patch.object(sw, "_read_ledger_unlocked", return_value=ledger), \
             patch.object(sw, "_write_ledger_unlocked") as write, \
             patch.object(sw.time, "time", return_value=NOW):
            key = sw.begin_attempt("case", "model", self.session())
            sw.finish_attempt(key, "completed", {"usage": {
                "input_tokens": 9, "output_tokens": 3, "total_tokens": 12,
                "cached_tokens": 11, "access_token": "offline-access-A",
            }})
            self.assertEqual(write.call_count, 2)
            entry = ledger["entries"][0]
            self.assertEqual(entry["status"], "completed")
            self.assertEqual(entry["usage"], {"input_tokens": 9, "output_tokens": 3,
                                               "total_tokens": 12})
            with self.assertRaises(sw.SIWCError):
                sw.finish_attempt(key, "completed", {"usage": {"total_tokens": 12}})
            self.assertEqual(write.call_count, 2)

    def test_failed_attempt_does_not_invent_token_usage(self):
        ledger = {"version": 1, "entries": []}
        with patch.object(sw, "_read_ledger_unlocked", return_value=ledger), \
             patch.object(sw, "_write_ledger_unlocked"), \
             patch.object(sw.time, "time", return_value=NOW):
            key = sw.begin_attempt("case", "model", self.session())
            sw.finish_attempt(key, "failed")
            self.assertIsNone(ledger["entries"][0]["usage"])

    def test_local_ledger_summary_never_claims_official_quota(self):
        ledger = {"version": 1, "entries": [
            {"status": "completed", "at": "test-date", "case_id": "case-1", "model": "model",
             "usage": {"input_tokens": 7, "output_tokens": 3, "total_tokens": 10}},
            {"status": "started", "at": "test-date", "case_id": "case-2", "model": "model",
             "usage": None},
            {"status": "failed", "at": "test-date", "case_id": "case-3", "model": "model",
             "usage": None},
            {"status": "cancelled", "at": "test-date", "case_id": "case-4", "model": "model",
             "usage": None},
        ]}
        with patch.object(sw, "_read_ledger_unlocked", return_value=ledger):
            snapshot = sw.ledger_snapshot()
        self.assertEqual((snapshot["attempts"], snapshot["completed"], snapshot["failed"],
                          snapshot["cancelled"], snapshot["in_progress"]), (4, 1, 1, 1, 1))
        self.assertEqual(snapshot["total_tokens"], 10)
        self.assertEqual(snapshot["total_tokens_reports"], 1)
        self.assertNotIn("quota", json.dumps(snapshot).lower())


if __name__ == "__main__":
    unittest.main()
