"""One *fictional* new-message event to a real Windows llama.cpp local model.

No Telegram process, session, network beyond localhost, ChatGPT token, or API.
Only run explicitly for a local model check. Stops only its owned server.
"""
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("BRILLIANT_PROJECT_ROOT", str(ROOT))
sys.path.insert(0, str(ROOT / "product"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from controller import EmbeddedController, Message, local_backend
from model_launcher import start_local_model, stop_local_model
from local_engine import healthcheck


def main() -> int:
    endpoint = "http://127.0.0.1:8080"
    print("LOCAL_EMBEDDED_EVENT_TEST synthetic=True; telegram_access=False; cloud=False", flush=True)
    print(start_local_model(endpoint=endpoint, variant="2B"), flush=True)
    try:
        deadline = time.monotonic() + 85
        while time.monotonic() < deadline and not healthcheck(endpoint):
            time.sleep(1)
        if not healthcheck(endpoint):
            print("FAIL local model did not become ready")
            return 2
        with_controller = EmbeddedController(local_infer=local_backend(endpoint), cooldown=0,
                                             moment_spacing=1)
        try:
            with_controller.set_mode("fictional-account", "fictional-chat", "moments")
            with_controller.seed_visible_context(
                "fictional-account", "fictional-chat",
                [Message("fictional-account", "fictional-chat", 1, "Аня", "Придёшь завтра на встречу?"),
                 Message("fictional-account", "fictional-chat", 2, "Борис", "Да, буду вовремя!")],
                user_confirmed=True,
            )
            event = Message("fictional-account", "fictional-chat", 3, "Аня", "Спасибо, до встречи!")
            future = with_controller.on_new_message(event)
            if future is None:
                print("FAIL local event was not scheduled")
                return 3
            badge = future.result(timeout=110)
            if badge is None or badge.message_id != 3:
                print("FAIL local event produced no usable response")
                return 4
            print("REAL_LOCAL_MODEL_COMPLETED category=" + badge.category +
                  " target_id=" + str(badge.message_id) +
                  " badge_visible=" + str(with_controller.get_badge(event.account, event.chat, 3) is not None),
                  flush=True)
            return 0
        finally:
            with_controller.close()
    finally:
        print("STOP_OWNED_LOCAL_MODEL", stop_local_model(), flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
