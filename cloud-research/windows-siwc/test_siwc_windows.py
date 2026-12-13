"""Offline tests only: all network/token operations are locally mocked."""
import io
import json
import os
import sys
import unittest
import urllib.parse
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import siwc_windows as sw


class OAuthContractTests(unittest.TestCase):
    def test_dynamic_registration_uses_official_endpoint_and_pkce(self):
        verifier = "A" * 70
        data = sw.auth_parameters(
            "urn:uuid:11111111-2222-4333-8444-555555555555",
            "http://127.0.0.1:39102/auth/callback",
            "test-state", "test-nonce", verifier)
        self.assertEqual(data["client_id"], "dynamic_agent_client")
        self.assertEqual(data["redirect_uri"], "http://127.0.0.1:39102/auth/callback")
        self.assertEqual(data["code_challenge_method"], "S256")
        self.assertEqual(data["code_challenge"],
                         sw.b64url(sw.hashlib.sha256(verifier.encode()).digest()))
        self.assertIn("chatgpt.tokens.use.direct", data["scope"])
        self.assertEqual(data["resource"], sw.API_ROOT)
        self.assertEqual(data["agent_name_hint"], sw.AGENT_NAME)
        self.assertNotIn("id_token_hint", data)

    def test_returning_client_binds_account_and_omits_agent_name(self):
        existing = {"client_id": "oaiapp_existing", "email": "fake@example.test", "id_token": "private"}
        data = sw.auth_parameters("urn:uuid:host", "http://127.0.0.1:5000/auth/callback",
                                  "st", "no", "test-verifier", existing)
        self.assertEqual(data["client_id"], existing["client_id"])
        self.assertNotIn("agent_name_hint", data)
        self.assertEqual(data["id_token_hint"], "private")

    def test_validate_callback_accepts_new_issued_id(self):
        self.assertEqual(sw.evaluate_callback({"state": "expected", "code": "demo",
                                               "client_id": "oaiapp_real"}, "expected", None),
                         ("demo", "oaiapp_real"))

    def test_validate_callback_rejects_wrong_state_and_client(self):
        with self.assertRaises(sw.SIWCError):
            sw.evaluate_callback({"state": "bad", "code": "demo",
                                  "client_id": "oaiapp_real"}, "expected", None)
        with self.assertRaises(sw.SIWCError):
            sw.evaluate_callback({"state": "expected", "code": "demo",
                                  "client_id": "oaiapp_different"}, "expected",
                                 {"client_id": "oaiapp_existing"})
        with self.assertRaises(sw.SIWCError):
            sw.evaluate_callback({"state": "expected", "code": "demo",
                                  "client_id": "dynamic_agent_client"}, "expected", None)

    def test_declined_authorization_fails_closed(self):
        with self.assertRaises(sw.SIWCError):
            sw.evaluate_callback({"state": "expected", "error": "access_denied"},
                                 "expected", None)


class InferenceContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.case_id = json.loads(sw.SOURCE.read_text(encoding="utf-8"))[0]["id"]

    def test_payload_contains_no_gold_or_unsupported_fields(self):
        payload, info = sw.build_synthetic_payload(self.case_id)
        self.assertEqual(info["id"], self.case_id)
        self.assertIsNone(payload["model"])
        self.assertIs(payload["store"], False)
        self.assertIs(payload["stream"], True)
        self.assertIsInstance(payload["input"], list)
        for field in ("temperature", "max_output_tokens", "top_p",
                      "previous_response_id", "response_format"):
            self.assertNotIn(field, payload)
        data = json.loads(payload["input"][0]["content"])
        self.assertEqual(set(data), {"target_id", "messages"})
        self.assertNotIn("gold", payload["input"][0]["content"])

    def test_sse_success_after_fragmented_chunking(self):
        events = (
            b'data: {"type":"response.output_text.delta","delta":"{\\"foo\\":"}\n\n'
            b'data: {"type":"response.output_text.delta","delta":"1}"}\r\n\r\n'
            b'data: {"type":"response.completed","response":{"status":"completed"}}\n\n'
            b"data: [DONE]\n\n"
        )
        text, metadata = sw.read_sse(io.BytesIO(events))
        self.assertEqual(text, '{"foo":1}')
        self.assertEqual(metadata["status"], "completed")

    def test_sse_rejects_incomplete(self):
        with self.assertRaises(sw.SIWCError):
            sw.read_sse(io.BytesIO(b'data: {"type":"response.output_text.delta","delta":"bad"}\n\n'))
        with self.assertRaises(sw.SIWCError):
            sw.read_sse(io.BytesIO(b'data: {"type":"response.failed","response":{"error":{"code":"limit"}}}\n\n'))
        with self.assertRaises(sw.SIWCError):
            sw.read_sse(io.BytesIO(b'data: {"type":"response.completed","response":{"status":"incomplete"}}\n\n'))

    def test_sse_aborts_oversized_output(self):
        long_delta = {"type": "response.output_text.delta", "delta": "x" * (sw.MAX_OUTPUT + 1)}
        serialized = b"data: " + json.dumps(long_delta).encode() + b"\n\n"
        with self.assertRaisesRegex(sw.SIWCError, "output limit"):
            sw.read_sse(io.BytesIO(serialized))

    def test_local_response_validation(self):
        _, info = sw.build_synthetic_payload(self.case_id)
        valid = {
            "target_message_id": info["target_id"], "author": info["author"],
            "category": "none", "evidence_ids": [], "explanation": "Недостаточно данных."
        }
        self.assertEqual(sw.validate_inference(json.dumps(valid), info)["category"], "none")
        valid["target_message_id"] = -22
        with self.assertRaises(sw.SIWCError):
            sw.validate_inference(json.dumps(valid), info)
        valid["target_message_id"] = info["target_id"]
        valid["evidence_ids"] = [-99]
        with self.assertRaises(sw.SIWCError):
            sw.validate_inference(json.dumps(valid), info)

    def test_cloud_disabled_without_explicit_opt_in(self):
        with self.assertRaises(sw.SIWCError):
            sw.analyse(self.case_id, "fake", False)
        with self.assertRaises(sw.SIWCError):
            sw.analyse(self.case_id, "fake", True, False)

    def test_send_uses_only_public_responses_api_and_streaming(self):
        class FakeResponse:
            headers = {"Content-Type": "text/event-stream; charset=utf-8"}
            def __enter__(self): return self
            def __exit__(self, *_): return False
            def __iter__(self):
                return iter([
                    b'data: {"type":"response.output_text.delta","delta":"ok"}\n',
                    b'\n',
                    b'data: {"type":"response.completed","response":{"status":"completed"}}\n',
                    b'\n',
                ])
        def fake_open(req, timeout):
            self.assertEqual(req.full_url, sw.API_ROOT + "/responses")
            self.assertEqual(req.get_header("Authorization"), "Bearer fake-test-token")
            data = json.loads(req.data)
            self.assertIs(data["store"], False)
            self.assertIs(data["stream"], True)
            self.assertNotIn("temperature", data)
            return FakeResponse()
        with patch.object(sw, "_open_request", side_effect=fake_open):
            text, meta = sw.response_request({
                "model": "fake", "store": False, "stream": True,
                "input": [{"role": "user", "content": "synthetic"}],
            }, "fake-test-token")
        self.assertEqual(text, "ok")
        self.assertEqual(meta["status"], "completed")

    @unittest.skipUnless(sys.platform == "win32", "Windows DPAPI only")
    def test_dpapi_roundtrip(self):
        secret = b"synthetic-check-only-\x01"
        ciphertext = sw.windows_protect(secret)
        self.assertNotEqual(ciphertext, secret)
        self.assertEqual(sw.windows_protect(ciphertext, decrypt=True), secret)


class IdentityTests(unittest.TestCase):
    @unittest.skipUnless(sw.jwt is not None, "Install PyJWT[crypto] before testing signature")
    def test_jwks_signature_audience_issuer_nonce_subject(self):
        from cryptography.hazmat.primitives.asymmetric import rsa
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        import jwt
        claims = {
            "iss": sw.AUTH_ROOT, "aud": "oaiapp_test", "sub": "account1",
            "exp": int(sw.time.time()) + 500, "iat": int(sw.time.time()),
            "nonce": "nonce-test"
        }
        signed = jwt.encode(claims, key, algorithm="RS256", headers={"kid": "k"})
        class MockJWK:
            def __init__(self, *args, **kwargs): pass
            def get_signing_key_from_jwt(self, value):
                return type("Key", (), {"key": key.public_key()})()
        with patch.object(sw, "http_json", return_value={
            "issuer": sw.AUTH_ROOT, "jwks_uri": sw.AUTH_ROOT + "/.well-known/jwks.json"
        }), patch.object(sw.jwt, "PyJWKClient", MockJWK):
            self.assertEqual(sw.validate_id_token(signed, "oaiapp_test", "nonce-test")["sub"], "account1")
            for wrong_audience, wrong_nonce, wrong_subject in [
                ("oaiapp_wrong", "nonce-test", None),
                ("oaiapp_test", "wrong-nonce", None),
                ("oaiapp_test", "nonce-test", "account2")
            ]:
                with self.assertRaises(sw.SIWCError):
                    sw.validate_id_token(signed, wrong_audience, wrong_nonce, wrong_subject)


if __name__ == "__main__":
    unittest.main()
