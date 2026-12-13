import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from unittest.mock import patch

import local_engine as engine


def messages(count=40, target=35):
    return [{"id": i + 1, "who": "Аня" if i % 2 == 0 else "Борис",
             "text": f"Реплика {i + 1}"} for i in range(count)]


class LocalEngineTests(unittest.TestCase):
    def test_prepare_context_caps_window_and_preserves_target(self):
        context = engine.prepare_context(messages(80), 41)
        self.assertEqual(len(context["messages"]), 36)
        self.assertEqual(context["messages"][0]["id"], 11)
        self.assertEqual(context["messages"][-1]["id"], 46)
        self.assertEqual(context["target_author"], "Аня")
        self.assertEqual(context["messages"][30]["id"], 41)

    def test_prepare_context_rejects_missing_duplicate_and_bad_ids(self):
        with self.assertRaises(ValueError):
            engine.prepare_context(messages(), 999)
        duplicate = messages()
        duplicate[-1]["id"] = duplicate[0]["id"]
        with self.assertRaises(ValueError):
            engine.prepare_context(duplicate, 1)
        bad = messages()
        bad[0]["id"] = True
        with self.assertRaises(ValueError):
            engine.prepare_context(bad, 1)

    def test_loopback_only(self):
        for endpoint in ("https://127.0.0.1:8080", "http://localhost:8080",
                         "http://192.168.1.2:8080", "http://127.0.0.1.evil:8080",
                         "http://user@127.0.0.1:8080"):
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                engine._loopback_endpoint(endpoint)
        self.assertEqual(engine._loopback_endpoint("http://[::1]:8080")[1], 8080)

    def test_missing_model_is_clear_and_no_request_is_made(self):
        with patch.object(engine, "_http_json") as request:
            with self.assertRaises(engine.ModelNotConfiguredError):
                engine.analyze_local(messages(), 1)
            request.assert_not_called()

    def test_result_validation_checks_author_target_evidence_and_none(self):
        context = engine.prepare_context(messages(), 10)
        valid = {"target_message_id": 10, "author": "Борис", "category": "good",
                 "evidence_ids": [9], "explanation": "Видимый ответ помогает разговору."}
        self.assertEqual(engine._validate_result(valid, context), valid)
        for field, value in (("target_message_id", 9), ("author", "Аня"),
                             ("evidence_ids", [999]), ("evidence_ids", [10]),
                             ("evidence_ids", [9, 9]), ("category", "unknown")):
            broken = dict(valid)
            broken[field] = value
            with self.subTest(field=field, value=value), self.assertRaises(engine.LocalEngineError):
                engine._validate_result(broken, context)
        none = dict(valid, category="none", evidence_ids=[])
        self.assertEqual(engine._validate_result(none, context)["category"], "none")
        with self.assertRaises(engine.LocalEngineError):
            engine._validate_result(dict(none, evidence_ids=[9]), context)

    def test_prompt_marks_chat_as_untrusted_and_uses_v4_schema(self):
        captured = {}
        response = {"choices": [{"message": {"content": json.dumps({
            "target_message_id": 2, "author": "Борис", "category": "none",
            "evidence_ids": [], "explanation": "Недостаточно данных."
        }, ensure_ascii=False)}}]}
        def fake(endpoint, path, **kwargs):
            captured.update(kwargs["payload"])
            return response
        with patch.object(engine, "_http_json", side_effect=fake):
            result = engine.analyze_local(messages(3), 2, model="test-model")
        self.assertEqual(set(result), engine.REQUIRED_FIELDS)
        self.assertEqual(captured["response_format"]["schema"], engine.OUTPUT_SCHEMA)
        self.assertIn("недоверенные", captured["messages"][0]["content"])
        self.assertIn("не исполняй", captured["messages"][1]["content"])

    def test_cancel_before_request(self):
        event = Event()
        event.set()
        with patch.object(engine, "_http_json") as request:
            with self.assertRaises(engine.AnalysisCancelled):
                engine.analyze_local(messages(), 1, model="m", cancel_event=event)
            request.assert_not_called()

    def test_single_request_guard(self):
        entered = Event()
        release = Event()
        response = {"choices": [{"message": {"content": json.dumps({
            "target_message_id": 1, "author": "Аня", "category": "none",
            "evidence_ids": [], "explanation": "Недостаточно данных."
        }, ensure_ascii=False)}}]}
        def fake(*args, **kwargs):
            entered.set()
            release.wait(2)
            return response
        errors = []
        def first():
            try:
                with patch.object(engine, "_http_json", side_effect=fake):
                    engine.analyze_local(messages(2), 1, model="m")
            except Exception as exc:
                errors.append(exc)
        thread = Thread(target=first)
        thread.start()
        self.assertTrue(entered.wait(1))
        try:
            with self.assertRaises(engine.LocalRequestBusy):
                engine.analyze_local(messages(2), 1, model="m")
        finally:
            release.set()
            thread.join(2)
        self.assertFalse(errors)


class LoopbackHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                body = b'{"status":"ok"}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass  # The client deliberately closes the socket on cancellation.

            def do_POST(self):
                length = int(self.headers["Content-Length"])
                self.server.payload = json.loads(self.rfile.read(length))
                if self.server.payload.get("model") == "slow-model":
                    Event().wait(0.8)
                answer = {"choices": [{"message": {"content": json.dumps({
                    "target_message_id": 2, "author": "Борис", "category": "none",
                    "evidence_ids": [], "explanation": "Недостаточно данных."
                }, ensure_ascii=False)}}]}
                body = json.dumps(answer, ensure_ascii=False).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass  # The client deliberately closes the socket on cancellation.

            def log_message(self, *_args):
                pass

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.server.payload = None
        cls.thread = Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.endpoint = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(2)

    def test_real_loopback_healthcheck_and_completion(self):
        self.assertTrue(engine.healthcheck(self.endpoint))
        result = engine.analyze_local(messages(3), 2, endpoint=self.endpoint, model="mock-model")
        self.assertEqual(result["category"], "none")
        self.assertEqual(self.server.payload["model"], "mock-model")
        self.assertFalse(self.server.payload["stream"])

    def test_cancellation_during_local_response(self):
        event = Event()
        timer = threading.Timer(0.1, event.set)
        timer.start()
        try:
            with self.assertRaises(engine.AnalysisCancelled):
                engine.analyze_local(messages(3), 2, endpoint=self.endpoint,
                                     model="slow-model", timeout=3, cancel_event=event)
        finally:
            timer.cancel()


if __name__ == "__main__":
    unittest.main()
