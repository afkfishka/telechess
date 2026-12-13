"""Offline regression tests for unexpected real Responses HTTP replies.

No account access, token reads, authorization or quota-consuming requests.
"""
import contextlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
import urllib.error
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
import siwc_windows as sw


class FakeHTTPResponse:
    def __init__(self, content_type, body=b"", status=200):
        self.headers = {"Content-Type": content_type}
        self.status = status
        self.body = body
        self.read_sizes = []
        self.closed = False
        self._position = 0

    def read(self, size):
        self.read_sizes.append(size)
        value = self.body[self._position:self._position + size]
        self._position += len(value)
        return value

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    def __iter__(self):
        if self.body:
            lines = self.body[self._position:].splitlines(keepends=True)
            self._position = len(self.body)
            return iter(lines)
        return iter([
            b'data: {"type":"response.output_text.delta","delta":"ok"}\n',
            b"\n",
            b'data: {"type":"response.completed","response":{"status":"completed"}}\n',
            b"\n",
        ])


PAYLOAD = {"model": "synthetic-model", "store": False, "stream": True, "input": []}


class UnexpectedResponseTests(unittest.TestCase):
    def call(self, response):
        with patch.object(sw, "_open_request", return_value=response) as open_request:
            result = sw.response_request(PAYLOAD, "synthetic-not-an-oauth-token")
            self.assertEqual(open_request.call_count, 1)
            return result

    def test_sse_content_type_is_case_and_whitespace_insensitive(self):
        fake = FakeHTTPResponse(" TEXT/EVENT-STREAM ; charset=utf-8")
        result, meta = self.call(fake)
        self.assertEqual(result, "ok")
        self.assertEqual(meta["status"], "completed")
        self.assertTrue(fake.closed)
        self.assertFalse(fake.read_sizes)

    def test_json_provider_error_code_visible_but_message_and_secrets_redacted(self):
        fake = FakeHTTPResponse("application/json; charset=utf-8", json.dumps({
            "error": {"code": "unsupported_parameter", "type": "invalid_request_error",
                      "message": "secret-model-prompt-and-user-info"},
            "token": "secret-oauth-token",
        }).encode())
        with self.assertRaises(sw.SIWCError) as error:
            self.call(fake)
        self.assertNotIsInstance(error.exception, sw.UnknownResponseOutcome)
        self.assertIn("HTTP 200", str(error.exception))
        self.assertIn("unsupported_parameter", str(error.exception))
        self.assertNotIn("secret", str(error.exception))
        self.assertTrue(fake.closed)
        self.assertTrue(all(0 <= n <= 8193 for n in fake.read_sizes))

    def test_non_stream_html_does_not_read_or_expose_body(self):
        fake = FakeHTTPResponse("text/html", b"<html>private-token-from-gateway</html>")
        with self.assertRaises(sw.UnknownResponseOutcome) as error:
            self.call(fake)
        self.assertIn("HTTP 200", str(error.exception))
        self.assertIn("text/html", str(error.exception))
        self.assertIn("unknown", str(error.exception))
        self.assertNotIn("private-token", str(error.exception))
        self.assertTrue(all(0 <= n <= 8193 for n in fake.read_sizes))
        self.assertTrue(fake.closed)

    def test_json_response_with_usage_is_not_falsely_counted_as_sse_success(self):
        fake = FakeHTTPResponse("application/json", json.dumps({
            "object": "response", "status": "completed",
            "output": [{"content": [{"text": "synthetic-answer-secret"}]}],
            "usage": {"input_tokens": 9, "output_tokens": 4, "total_tokens": 13},
        }).encode())
        with self.assertRaises(sw.UnknownResponseOutcome) as error:
            self.call(fake)
        self.assertIn("completion not verified", str(error.exception))
        self.assertNotIn("synthetic-answer-secret", str(error.exception))
        self.assertEqual(error.exception.response_metadata,
                         {"usage": {"input_tokens": 9, "output_tokens": 4, "total_tokens": 13}})
        self.assertTrue(fake.closed)

    def test_malformed_or_oversized_json_is_unknown_not_leaked(self):
        for body in (b'{"error":"private-incomplete', b"a" * 100000):
            with self.subTest(length=len(body)):
                fake = FakeHTTPResponse("application/problem+json", body)
                with self.assertRaises(sw.UnknownResponseOutcome) as error:
                    self.call(fake)
                self.assertNotIn("private-incomplete", str(error.exception))
                self.assertTrue(all(0 <= n <= 8193 for n in fake.read_sizes))
                self.assertTrue(fake.closed)

    def test_invalid_provider_error_codes_never_reflected(self):
        fake = FakeHTTPResponse("application/json", json.dumps({
            "error": {"code": "secret@example.invalid/private/token", "message": "private"}
        }).encode())
        with self.assertRaises(sw.SIWCError) as error:
            self.call(fake)
        self.assertNotIn("secret@example.invalid", str(error.exception))
        self.assertNotIn("private", str(error.exception))

    def test_sse_without_content_type_is_accepted_only_after_completed_event(self):
        fake = FakeHTTPResponse("", body=(
            b'event: response.created\n'
            b'data: {"type":"response.created","response":{"status":"in_progress"}}\n\n'
            b'data: {"type":"response.output_text.delta","delta":"ok"}\n\n'
            b'data: {"type":"response.completed","response":{"status":"completed"}}\n\n'))
        output, final = self.call(fake)
        self.assertEqual(output, "ok")
        self.assertEqual(final["status"], "completed")
        self.assertTrue(fake.closed)

    def test_sse_with_proxy_rewritten_text_plain_type_is_recognized(self):
        fake = FakeHTTPResponse("text/plain; charset=utf-8", body=(
            b'data: {"type":"response.output_text.delta","delta":"ok"}\n\n'
            b'data: {"type":"response.completed","response":{"status":"completed"}}\n\n'))
        result, meta = self.call(fake)
        self.assertEqual(result, "ok")
        self.assertEqual(meta["status"], "completed")
        self.assertTrue(fake.closed)

    def test_real_loopback_http_stream_without_content_type(self):
        """Use a real HTTPResponse parser; never contact OpenAI or send credentials."""
        class FixtureServer(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.wfile.write(
                    b'data: {"type":"response.output_text.delta","delta":"loopback"}\n\n'
                    b'data: {"type":"response.completed","response":{"status":"completed"}}\n\n')

            def log_message(self, *_):
                pass

        with HTTPServer(("127.0.0.1", 0), FixtureServer) as server:
            thread = threading.Thread(target=server.handle_request, daemon=True)
            thread.start()
            # The actual tested request is still constructed to the official API.
            # Replace only the *transport*, opening a local mock endpoint instead.
            def local_transport(request, timeout):
                self.assertEqual(request.full_url, sw.API_ROOT + "/responses")
                return urllib.request.urlopen(
                    f"http://127.0.0.1:{server.server_port}/synthetic", timeout=timeout)
            with patch.object(sw, "_open_request", side_effect=local_transport):
                output, final = sw.response_request(PAYLOAD, "fake-not-an-oauth-token")
            thread.join(timeout=3)
        self.assertEqual(output, "loopback")
        self.assertEqual(final["status"], "completed")

    def test_missing_header_with_json_error_is_not_mistaken_for_stream(self):
        fake = FakeHTTPResponse("", body=json.dumps({
            "detail": "sensitive-account-policy",
        }).encode())
        with self.assertRaises(sw.SIWCError) as error:
            self.call(fake)
        self.assertNotIsInstance(error.exception, sw.UnknownResponseOutcome)
        self.assertIn("provider admission detail", str(error.exception))
        self.assertNotIn("sensitive-account-policy", str(error.exception))
        self.assertTrue(fake.closed)

    def test_missing_header_with_html_page_does_not_count_as_success(self):
        fake = FakeHTTPResponse("", body=b'<!DOCTYPE html><html>vpn-secret</html>')
        with self.assertRaises(sw.UnknownResponseOutcome) as error:
            self.call(fake)
        self.assertIn("possible VPN/proxy page", str(error.exception))
        self.assertNotIn("vpn-secret", str(error.exception))
        self.assertTrue(fake.closed)

    def test_missing_header_with_truncated_sse_refuses_success(self):
        fake = FakeHTTPResponse("", body=(
            b'data: {"type":"response.output_text.delta","delta":"partial"}\n\n'))
        with self.assertRaisesRegex(sw.SIWCError, "without response.completed"):
            self.call(fake)
        self.assertTrue(fake.closed)

    def test_network_interruption_after_http_response_is_unknown_outcome(self):
        class Interrupted(FakeHTTPResponse):
            def __iter__(self):
                raise OSError("private-proxy-socket")
        fake = Interrupted("text/event-stream")
        with self.assertRaises(sw.UnknownResponseOutcome) as error:
            self.call(fake)
        self.assertNotIn("private-proxy-socket", str(error.exception))
        self.assertTrue(fake.closed)

    def test_http_403_policy_error_preserves_authorization_and_shows_safe_code(self):
        provider_error = urllib.error.HTTPError(
            sw.API_ROOT + "/responses", 403, "Forbidden",
            {"Content-Type": "application/json", "x-request-id": "req_ABC123"},
            io.BytesIO(json.dumps({
                "error": {"code": "subscription_sharing_route_not_supported",
                          "param": "tools", "message": "secret-internal-account-info"}
            }).encode()),
        )
        with patch.object(sw, "_open_request", side_effect=provider_error), \
             patch.object(sw, "invalidate_access_token_if_current") as invalidate:
            with self.assertRaises(sw.SIWCError) as error:
                sw.response_request(PAYLOAD, "fake-not-an-oauth-token")
        invalidate.assert_not_called()
        self.assertIn("HTTP 403", str(error.exception))
        self.assertIn("subscription_sharing_route_not_supported", str(error.exception))
        self.assertIn("req_ABC123", str(error.exception))
        self.assertIn("param=tools", str(error.exception))
        self.assertNotIn("secret-internal-account-info", str(error.exception))

    def test_unknown_response_has_explicit_ledger_status_and_reported_usage(self):
        with tempfile.TemporaryDirectory(prefix="brilliant-response-diagnostics-") as temp:
            base = Path(temp)
            session = {"client_id": "oaiapp_synthetic", "sub": "synthetic-person",
                       "access_token": "offline-placeholder", "expires_at": int(time.time())+3600}
            first_case = json.loads(sw.SOURCE.read_text(encoding="utf-8"))[0]["id"]
            fake = FakeHTTPResponse("application/json", json.dumps({
                "status": "completed", "usage": {
                    "input_tokens": 21, "output_tokens": 6, "total_tokens": 27}
            }).encode())
            with patch.object(sw, "STORAGE", base), \
                 patch.object(sw, "LEDGER_FILE", base / "local.dpapi"), \
                 patch.object(sw, "LEDGER_LOCK", base / "ledger.lock"), \
                 patch.object(sw, "REQUEST_LOCK", base / "request.lock"), \
                 patch.object(sw, "get_session_with_access", return_value=session), \
                 patch.object(sw, "discover_models", return_value=[{"slug": "synthetic-model"}]), \
                 patch.object(sw, "_open_request", return_value=fake) as open_request, \
                 contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(sw.UnknownResponseOutcome):
                    sw.analyse(first_case, "synthetic-model", True, True)
                result = sw.ledger_snapshot()
            self.assertEqual(open_request.call_count, 1)
            self.assertEqual(result["attempts"], 1)
            self.assertEqual(result["unknown"], 1)
            self.assertEqual(result["completed"], 0)
            self.assertEqual(result["failed"], 0)
            self.assertEqual(result["total_tokens"], 27)
            self.assertEqual(result["total_tokens_reports"], 1)


if __name__ == "__main__":
    unittest.main()
