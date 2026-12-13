"""Embedded, local-only event controller for Telegram-like message views.

This component belongs *inside* the Telegram client/plugin adapter. It has no
standalone UI, no Telegram session/API access and no network transport. Adapters
must call ``on_new_message`` as Telegram renders/receives a new message and use
``get_badge`` when drawing its exact message cell.

Opt-in is per account and chat, disabled by default. Local model runs in one
background worker while the client is open. Manual history review is initiated
only by an explicit context-menu action. Neither route calls a cloud provider.
"""
from __future__ import annotations

from collections import defaultdict, deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
from itertools import islice
import json
import threading
import time
from typing import Callable, Iterable, Mapping


CATEGORIES = frozenset({"brilliant", "great", "best", "excellent", "good", "book",
                        "inaccuracy", "mistake", "miss", "blunder", "none"})
MODES = frozenset({"off", "moments", "all"})
MAX_CONTEXT_MESSAGES = 36
MAX_CURRENT_MESSAGES = 150
MAX_TEXT_CHARS = 2500
MAX_HISTORY_TARGETS = 40
MAX_QUEUE = 40
MAX_EXPLANATION = 500
MAX_HISTORY_CONTEXT = 36


class IntegrationError(ValueError):
    pass


@dataclass(frozen=True)
class Message:
    account: str
    chat: str
    id: int
    author: str
    text: str
    date: str = ""


@dataclass(frozen=True)
class Badge:
    account: str
    chat: str
    message_id: int
    category: str
    explanation: str
    evidence_ids: tuple[int, ...]
    context_hash: str
    source: str = "local"


def _scope(account: str, chat: str) -> tuple[str, str]:
    if not isinstance(account, str) or not isinstance(chat, str) or not account or not chat:
        raise IntegrationError("Telegram account/chat keys must be nonempty strings")
    if len(account) > 160 or len(chat) > 160:
        raise IntegrationError("Telegram account/chat key too long")
    return account, chat


def _clean(message: Message, account: str, chat: str) -> Message:
    if not isinstance(message, Message):
        raise IntegrationError("Native adapter must provide normalized Message")
    if _scope(message.account, message.chat) != (account, chat):
        raise IntegrationError("Message account/chat does not match the enabled chat")
    if type(message.id) is not int or message.id < 0:
        raise IntegrationError("Message ID must be an unsigned integer")
    if not isinstance(message.author, str) or not message.author.strip() or len(message.author) > 120:
        raise IntegrationError("Sender name is invalid")
    if not isinstance(message.text, str):
        raise IntegrationError("Message body must be text")
    date = message.date if isinstance(message.date, str) else ""
    return Message(account, chat, message.id, message.author, message.text[:MAX_TEXT_CHARS], date[:64])


def _window(messages: Iterable[Message], account: str, chat: str, target_id: int) -> list[Message]:
    source = [_clean(m, account, chat) for m in islice(messages, 5001)]
    if len(source) > 5000:
        raise IntegrationError("Too many source messages in a single review request")
    ids = [m.id for m in source]
    if len(ids) != len(set(ids)):
        raise IntegrationError("Duplicate message IDs")
    if type(target_id) is not int or target_id not in ids:
        raise IntegrationError("Target is missing from this chat")
    index = ids.index(target_id)
    chosen = source[max(0, index-30):index+6]
    # Target may be blank; don't invent a model classification.
    if not source[index].text.strip():
        raise IntegrationError("Target has no text to analyze")
    return chosen


def _digest(messages: list[Message]) -> str:
    context = [(m.id, m.author, m.text) for m in messages]
    return hashlib.sha256(json.dumps(context, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def _validate(output: dict, messages: list[Message], target_id: int, digest: str) -> Badge:
    required = {"target_message_id", "author", "category", "evidence_ids", "explanation"}
    if not isinstance(output, dict) or set(output) != required:
        raise IntegrationError("Invalid model output schema")
    target = next(m for m in messages if m.id == target_id)
    if type(output["target_message_id"]) is not int or output["target_message_id"] != target_id:
        raise IntegrationError("Wrong target ID in model response")
    if (not isinstance(output["author"], str) or output["author"] != target.author or
            not isinstance(output["category"], str) or output["category"] not in CATEGORIES):
        raise IntegrationError("Model confused author or category")
    evidence = output["evidence_ids"]
    if (not isinstance(evidence, list) or len(evidence) > 3 or
            any(type(n) is not int or n == target_id or n not in {m.id for m in messages}
                for n in evidence) or len(set(evidence)) != len(evidence)):
        raise IntegrationError("Evidence IDs invalid")
    if output["category"] == "none" and evidence:
        raise IntegrationError("None must have no evidence")
    exp = output["explanation"]
    if not isinstance(exp, str) or not 1 <= len(exp.strip()) <= MAX_EXPLANATION:
        raise IntegrationError("Explanation invalid")
    return Badge(target.account, target.chat, target_id, output["category"], exp.strip(),
                 tuple(evidence), digest)


class EmbeddedController:
    """Event-driven, cancellation-aware local analysis and per-chat badge state.

    ``local_infer`` receives a bounded list of dictionaries and target message ID,
    and must return the five-field model JSON. Default adapters use local llama.cpp.
    Windows may inject a separately consented, authenticated loopback ChatGPT bridge;
    this controller never makes a direct cloud request or selects a provider.
    ``repaint`` must schedule a UI-thread update for that message ID; worker
    threads must not manipulate Qt/Android views directly.
    """

    def __init__(self, *, local_infer: Callable[[list[dict], int, threading.Event], dict],
                 repaint: Callable[[str, str, int], None] | None = None, cooldown: float = 10,
                 moment_spacing: int = 20, reuse_completed: bool = False):
        if not callable(local_infer):
            raise IntegrationError("A local inference callback is required")
        self._local_infer = local_infer
        self._repaint = repaint or (lambda account, chat, message_id: None)
        self._lock = threading.RLock()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="brilliant-local")
        self._closed = False
        self._modes: dict[tuple[str, str], str] = {}
        self._texts: dict[tuple[str, str], deque[Message]] = {}
        self._badges: dict[tuple[str, str, int], Badge] = {}
        self._generation: dict[tuple[str, str], int] = defaultdict(int)
        self._pending: dict[tuple[str, str, int], Future] = {}
        self._completed: dict[tuple[str, str, int], Badge] = {}
        self._reuse_completed = reuse_completed
        self._cancel = threading.Event()
        self._chat_cancels: dict[tuple[str, str], threading.Event] = {}
        self._last_attempt = 0.0
        self._last_candidate: dict[tuple[str, str], int] = defaultdict(lambda: -10_000)
        self._count: dict[tuple[str, str], int] = defaultdict(int)
        self._cooldown = max(float(cooldown), 0.0)
        self._spacing = max(1, min(int(moment_spacing), 100))

    def mode(self, account: str, chat: str) -> str:
        with self._lock:
            return self._modes.get(_scope(account, chat), "off")

    def set_mode(self, account: str, chat: str, mode: str):
        key = _scope(account, chat)
        if mode not in MODES:
            raise IntegrationError("Unknown analysis mode")
        repaint = []
        with self._lock:
            self._assert_open()
            if self._modes.get(key, "off") == mode:
                return
            self._generation[key] += 1
            self._evict_pending(key)
            previous_cancel = self._chat_cancels.get(key)
            if previous_cancel is not None:
                previous_cancel.set()
            self._chat_cancels[key] = threading.Event()
            self._modes[key] = mode
            if mode == "off":
                # The hidden state does not expose ratings and removes ephemeral text.
                self._texts.pop(key, None)
                repaint = [k for k in self._badges if k[:2] == key]
                self._badges = {k: v for k, v in self._badges.items() if k[:2] != key}
                self._forget_completed(key)
                self._last_candidate.pop(key, None)
                self._count.pop(key, None)
        # Always request repaint outside the controller's data mutex; the
        # adapter posts it to Qt/Android UI thread and never blocks this worker.
        for account_key, chat_key, message_id in repaint:
            self._repaint(account_key, chat_key, message_id)

    def _assert_open(self):
        if self._closed:
            raise IntegrationError("Controller was closed")

    def _evict_pending(self, key: tuple[str, str]):
        """Never reuse a Future from a previously disabled/edited generation."""
        for item, future in list(self._pending.items()):
            if item[:2] == key:
                future.cancel()
                self._pending.pop(item, None)

    def _forget_completed(self, key):
        for item in tuple(self._completed):
            if item[:2] == key:
                self._completed.pop(item, None)

    def cancel_pending(self, account: str, chat: str):
        """Stop current/queued jobs without removing existing scores or consent."""
        key = _scope(account, chat)
        with self._lock:
            self._assert_open()
            self._generation[key] += 1
            previous = self._chat_cancels.get(key)
            if previous is not None:
                previous.set()
            self._chat_cancels[key] = threading.Event()
            self._evict_pending(key)

    def on_new_message(self, message: Message) -> Future | None:
        """Called by native new-message event, never by polling Telegram history."""
        key = _scope(message.account, message.chat)
        with self._lock:
            self._assert_open()
            mode = self._modes.get(key, "off")
            if mode == "off":
                return None  # do not even read/store message.text
            normalized = _clean(message, *key)
            if not normalized.text.strip():
                return None
            chat_buffer = self._texts.setdefault(key, deque(maxlen=MAX_CURRENT_MESSAGES))
            if any(row.id == normalized.id for row in chat_buffer):
                # Repeated delivery isn't a new message. Explicit edits use on_edit.
                return None
            chat_buffer.append(normalized)
            self._count[key] += 1
            if mode == "moments":
                interesting = ("?", "!", "прости", "спасибо", "почему", "давай",
                               "когда", "извини", "соглас", "помоги")
                content = normalized.text.casefold()
                if (self._count[key] - self._last_candidate[key] < self._spacing or
                        not any(word in content for word in interesting)):
                    return None
                self._last_candidate[key] = self._count[key]
            return self._schedule(key, normalized.id, list(chat_buffer))

    def seed_visible_context(self, account: str, chat: str, messages: Iterable[Message],
                             *, user_confirmed: bool) -> int:
        """Use at most 30 already-visible messages AFTER consent, without inference.

        The native Telegram adapter must obtain these messages from its normal
        in-memory chat view; this function never fetches Telegram history.
        After seeding, the next *new* message gets real preceding context.
        """
        key = _scope(account, chat)
        if not user_confirmed:
            raise IntegrationError("Loading visible context requires explicit chat consent")
        with self._lock:
            self._assert_open()
            if self._modes.get(key, "off") == "off":
                raise IntegrationError("Enable this chat first")
            collected = [_clean(m, *key) for m in islice(messages, 31)]
            if len(collected) > 30:
                raise IntegrationError("At most 30 visible messages are accepted")
            ids = [m.id for m in collected]
            if len(ids) != len(set(ids)):
                raise IntegrationError("Duplicate message IDs in visible context")
            self._texts[key] = deque(collected, maxlen=MAX_CURRENT_MESSAGES)
            return len(collected)

    def review_history(self, account: str, chat: str, messages: Iterable[Message],
                       targets: Iterable[int], *, user_confirmed: bool) -> list[Future]:
        """Manual old-message review only, after the host's explicit UI action."""
        key = _scope(account, chat)
        if not user_confirmed:
            raise IntegrationError("History review requires an explicit UI confirmation")
        with self._lock:
            self._assert_open()
            if self._modes.get(key, "off") == "off":
                raise IntegrationError("Enable analysis for this chat first")
            sequence = [_clean(m, *key) for m in islice(messages, 5001)]
            ids = [m.id for m in sequence]
            if len(ids) > 5000 or len(ids) != len(set(ids)):
                raise IntegrationError("Invalid historical message range")
            targets = list(islice(targets, MAX_HISTORY_TARGETS + 1))
            if not targets or len(targets) > MAX_HISTORY_TARGETS or len(set(targets)) != len(targets):
                raise IntegrationError("Select 1–40 distinct messages for manual history review")
            if any(type(n) is not int or n not in ids for n in targets):
                raise IntegrationError("History target outside provided chat")
            return [self._schedule(key, n, sequence) for n in targets]

    def _schedule(self, key: tuple[str, str], target: int, messages: list[Message]) -> Future:
        self._assert_open()
        pending_key = (*key, target)
        if pending_key in self._pending and not self._pending[pending_key].done():
            return self._pending[pending_key]
        if sum(not f.done() for f in self._pending.values()) >= MAX_QUEUE:
            raise IntegrationError("Local review queue is full")
        window = _window(messages, *key, target)
        version = self._generation[key]
        digest = _digest(window)
        cached = self._completed.get(pending_key) if self._reuse_completed else None
        if cached is not None and cached.context_hash == digest:
            done = Future()
            done.set_result(cached)
            return done
        chat_cancel = self._chat_cancels.setdefault(key, threading.Event())

        def run() -> Badge | None:
            if self._closed or self._cancel.is_set() or chat_cancel.is_set():
                return None
            with self._lock:
                if self._generation[key] != version or self._modes.get(key, "off") == "off":
                    return None
                elapsed = time.monotonic() - self._last_attempt
            # Outside lock, no UI blockage. Cooldown rate-limits local hardware.
            if elapsed < self._cooldown:
                if chat_cancel.wait(self._cooldown - elapsed) or self._cancel.is_set():
                    return None
            with self._lock:
                if self._generation[key] != version or self._closed or chat_cancel.is_set():
                    return None
                self._last_attempt = time.monotonic()
            context = [{"id": m.id, "who": m.author, "text": m.text} for m in window]
            try:
                answer = self._local_infer(context, target, chat_cancel)
            except Exception:
                if self._closed or self._cancel.is_set() or chat_cancel.is_set():
                    return None
                # Backends can include user quotes or local paths in exceptions.
                # Only a generic bounded reason may reach the Telegram host.
                raise IntegrationError("Локальная модель завершилась с ошибкой; оценка не выставлена") from None
            if self._closed or self._cancel.is_set() or chat_cancel.is_set():
                return None
            badge = _validate(answer, window, target, digest)
            with self._lock:
                if (self._closed or self._cancel.is_set() or chat_cancel.is_set()
                        or self._generation[key] != version
                        or self._modes.get(key, "off") == "off"):
                    return None
                if badge.category != "none":
                    self._badges[pending_key] = badge
                else:
                    self._badges.pop(pending_key, None)
                if self._reuse_completed:
                    self._completed.pop(pending_key, None)
                    self._completed[pending_key] = badge
                    while len(self._completed) > 2048:
                        self._completed.pop(next(iter(self._completed)))
            self._repaint(key[0], key[1], target)
            return badge

        future = self._executor.submit(run)
        self._pending[pending_key] = future
        def forget(completed: Future) -> None:
            # A long-lived Telegram client may see millions of new messages.
            # Retain no completed Future objects or captured input payloads.
            with self._lock:
                if self._pending.get(pending_key) is completed:
                    self._pending.pop(pending_key, None)
        future.add_done_callback(forget)
        return future

    def on_edit(self, message: Message):
        """Edited content invalidates badges which relied on nearby messages."""
        key = _scope(message.account, message.chat)
        repaint = []
        with self._lock:
            if self._modes.get(key, "off") == "off":
                return
            new = _clean(message, *key)
            buffer = self._texts.get(key)
            if buffer:
                self._texts[key] = deque((new if m.id == new.id else m for m in buffer),
                                         maxlen=MAX_CURRENT_MESSAGES)
            self._generation[key] += 1
            self._forget_completed(key)
            self._evict_pending(key)
            previous_cancel = self._chat_cancels.get(key)
            if previous_cancel is not None:
                previous_cancel.set()
            self._chat_cancels[key] = threading.Event()
            to_remove = [k for k in self._badges if k[:2] == key]
            for k in to_remove:
                self._badges.pop(k, None)
                repaint.append(k)
        for item in repaint:
            self._repaint(*item)

    def on_delete(self, account: str, chat: str, message_id: int):
        key = _scope(account, chat)
        repaint = []
        with self._lock:
            if self._modes.get(key, "off") == "off":
                return
            if key in self._texts:
                self._texts[key] = deque((m for m in self._texts[key] if m.id != message_id),
                                         maxlen=MAX_CURRENT_MESSAGES)
            self._generation[key] += 1
            self._forget_completed(key)
            self._evict_pending(key)
            previous_cancel = self._chat_cancels.get(key)
            if previous_cancel is not None:
                previous_cancel.set()
            self._chat_cancels[key] = threading.Event()
            for k in list(self._badges):
                if k[:2] == key:
                    self._badges.pop(k)
                    repaint.append(k)
        for item in repaint:
            self._repaint(*item)

    def get_badge(self, account: str, chat: str, message_id: int) -> Badge | None:
        """Native renderer asks by exact account/chat/message, never by row index."""
        key = _scope(account, chat)
        with self._lock:
            if self._modes.get(key, "off") == "off":
                return None
            return self._badges.get((*key, message_id))

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._cancel.set()
            for event in self._chat_cancels.values():
                event.set()
            self._texts.clear()
            self._badges.clear()
            self._completed.clear()
            # Future.cancel() invokes completion callbacks synchronously. A
            # callback may remove its own entry; never iterate a live dict.
            pending = tuple(self._pending.values())
            self._pending.clear()
        for future in pending:
            future.cancel()
        self._executor.shutdown(wait=False, cancel_futures=True)


def local_backend(endpoint: str = "http://127.0.0.1:8080"):
    """Returns a callback that uses only existing localhost llama.cpp adapter."""
    # Keep the Telegram plugin sandbox free of process-launcher imports.
    import os
    from pathlib import Path
    import sys
    project = Path(os.environ.get("BRILLIANT_PROJECT_ROOT") or Path(__file__).resolve().parents[2])
    product = str(project / "product")
    if product not in sys.path:
        sys.path.append(product)
    try:
        from brilliant_local_engine import _http_json, analyze_local
    except ImportError:
        from local_engine import _http_json, analyze_local

    def infer(context: list[dict], target: int, cancel: threading.Event):
        response = _http_json(endpoint, "/v1/models", timeout=3.0, cancel_event=cancel)
        models = response.get("data", []) if isinstance(response, dict) else []
        model = next((row["id"] for row in models if isinstance(row, dict)
                      and isinstance(row.get("id"), str) and 0 < len(row["id"]) <= 200), None)
        if model is None:
            raise IntegrationError("Local llama.cpp server has no loaded model")
        return analyze_local(context, target, endpoint=endpoint,
                             model=model, cancel_event=cancel)
    return infer
