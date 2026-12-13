"""Per-request opt-in OpenAI SIWC for *user-selected* conversation fragments.

No hidden fallback to paid API keys, no automatic retries, no background sends.
Provider usage is recorded only when actually returned. Private text is not logged.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
import threading

from app_core import ReviewError, selected_context, validated_rating


ROOT = Path(os.environ.get("BRILLIANT_PROJECT_ROOT") or Path(__file__).resolve().parents[1])
WINDOWS_SIWC = ROOT / "cloud-research" / "windows-siwc"
BENCHMARK = ROOT / "android-benchmark"
for path in (str(WINDOWS_SIWC), str(BENCHMARK)):
    if path not in sys.path:
        sys.path.insert(0, path)


class CloudConsentError(ReviewError):
    pass


def build_preview(messages: list, target_id: int) -> tuple[dict, list[dict], str]:
    """Produce exactly the case payload which will be sent after later consent."""
    from holdout_eval import RUBRIC
    context = selected_context(messages, target_id)
    input_content = json.dumps({"target_id": target_id, "messages": context},
                               ensure_ascii=False, separators=(",", ":"))
    payload = {
        "model": None, "store": False, "stream": True, "instructions": RUBRIC,
        "input": [{"role": "user", "content": input_content}],
    }
    if len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) > 24_000:
        raise ReviewError("Контекст слишком длинный для безопасной облачной отправки")
    fingerprint = hashlib.sha256(input_content.encode()).hexdigest()
    return payload, context, fingerprint


def cloud_review(messages: list, target_id: int, model: str, *,
                 preview_fingerprint: str, explicit_user_consent: bool,
                 no_paid_credits_confirmed: bool, chat_enabled: bool,
                 cancel_event: threading.Event | None = None) -> tuple[dict, dict | None]:
    """One single confirmed review. All checks precede any network or ledger write."""
    if not (explicit_user_consent and no_paid_credits_confirmed and chat_enabled):
        raise CloudConsentError("Для одного облачного запроса требуется согласие на чат и подтверждение credits")
    payload, context, actual = build_preview(messages, target_id)
    if actual != preview_fingerprint:
        raise CloudConsentError("Содержимое или контекст изменились после предпросмотра; запрос отменён")
    if cancel_event is not None and cancel_event.is_set():
        raise CloudConsentError("Запрос отменён до отправки")
    import siwc_windows as api
    # Explicitly no API key; read the existing user-authorized OAuth session.
    with api.process_lock(api.REQUEST_LOCK, timeout=0.3):
        allowed = {entry["slug"] for entry in api.discover_models()}
        if model not in allowed:
            raise CloudConsentError("Выбранная модель не предоставлена подключённому аккаунту")
        session = api.get_session_with_access()
        payload["model"] = model
        if cancel_event is not None and cancel_event.is_set():
            raise CloudConsentError("Запрос отменён до отправки")
        # A non-identifying opaque ID; no chat identifiers or text saved in SIWC ledger.
        request_id = api.begin_attempt("review-" + secrets.token_hex(7), model, session)
        try:
            response_text, complete = api.response_request(payload, session["access_token"], cancel_event)
        except api.UnknownResponseOutcome as exc:
            api.finish_attempt(request_id, "unknown", exc.response_metadata)
            raise
        except Exception:
            api.finish_attempt(request_id, "cancelled" if cancel_event is not None and
                               cancel_event.is_set() else "failed")
            raise
        # Actual provider completion/usage is recorded before semantic parsing.
        api.finish_attempt(request_id, "completed", complete)
        rating = validated_rating(response_text, context, target_id)
        usage = complete.get("usage")
        return rating, usage if isinstance(usage, dict) else None
