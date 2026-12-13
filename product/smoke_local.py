"""Opt-in single fictional local-model smoke test. Never contacts OpenAI.

Run only when the user explicitly wants a hardware smoke test. Starts/stops
only an owned llama-server process; never changes downloaded model weights.
"""
import json
import time

from local_engine import analyze_local, healthcheck, LocalEngineError
from model_launcher import start_local_model, stop_local_model, local_model_id


def main():
    endpoint = "http://127.0.0.1:8080"
    messages = [
        {"id": 1, "who": "Аня", "text": "Ты успеешь к началу встречи?"},
        {"id": 2, "who": "Борис", "text": "Да, буду за пять минут до начала."},
        {"id": 3, "who": "Аня", "text": "Отлично, спасибо!"},
    ]
    print("LOCAL_ONLY_SAFETY_CONFIRMATION: loopback, fictional messages, no cloud")
    print("START:", start_local_model(endpoint=endpoint, variant="2B"))
    try:
        deadline = time.monotonic() + 85
        while time.monotonic() < deadline:
            if healthcheck(endpoint):
                break
            time.sleep(1)
        else:
            raise RuntimeError("Local llama-server /health did not become ready")
        model = local_model_id(endpoint)
        print("MODEL_AVAILABLE", model)
        try:
            result = analyze_local(messages, 2, endpoint=endpoint, model=model, timeout=100)
            print("ONE_SYNTHETIC_LOCAL_RESULT", json.dumps(result, ensure_ascii=False))
        except LocalEngineError as exc:
            # A schema/semantic validation failure remains a real failure, not success.
            print("LOCAL_MODEL_VALIDATION_FAILURE", type(exc).__name__, str(exc))
            return 2
        return 0
    finally:
        print("STOP_OWNED_SERVER", stop_local_model())


if __name__ == "__main__":
    raise SystemExit(main())
