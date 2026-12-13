"""Privacy-first shared GUI logic, validation and encrypted local review cache.

No Telegram network access or automatic cloud calls originate from this module.
Results are subjective entertainment labels; no human ranking is computed.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import html
import json
import os
from pathlib import Path
import sys


CATEGORIES = {
    "brilliant": ("!!", "Блестящий", "#e4a449"),
    "great": ("!", "Отличный ход", "#57bc9d"),
    "best": ("★", "Лучший", "#5bbab5"),
    "excellent": ("✓", "Превосходный", "#76c19e"),
    "good": ("+", "Хороший", "#9aba9c"),
    "book": ("≡", "Теория", "#9199ad"),
    "inaccuracy": ("?!", "Неточность", "#dfbf79"),
    "mistake": ("?", "Ошибка", "#de9967"),
    "miss": ("×", "Упущенная возможность", "#c78cba"),
    "blunder": ("??", "Зевок", "#df7276"),
    "none": ("—", "Недостаточно данных", "#84919f"),
}
REQUIRED = {"target_message_id", "author", "category", "evidence_ids", "explanation"}
MAX_CONTEXT_CHARS = 12_500
MAX_PER_MESSAGE_CHARS = 2_500
MAX_MESSAGES_FOR_REVIEW = 100_000


class ReviewError(ValueError):
    pass


def field(message, name, default=None):
    """Accept dataclass Message or dict, without importing optional adapters."""
    if isinstance(message, dict):
        value = message.get(name, default)
    else:
        value = getattr(message, name, default)
    if name == "author" and value is None:
        value = field(message, "who", default)
    return value


def message_dict(message) -> dict:
    msgid = field(message, "id")
    author = field(message, "author")
    content = field(message, "text", "")
    if type(msgid) is not int or msgid < 0:
        raise ReviewError("Некорректный ID сообщения в импорте")
    if not isinstance(author, str) or not author.strip():
        raise ReviewError("Неизвестный отправитель сообщения")
    if not isinstance(content, str):
        raise ReviewError("Ожидался текст сообщения")
    return {"id": msgid, "who": author[:120].strip(), "text": content[:MAX_PER_MESSAGE_CHARS],
            "date": str(field(message, "date", ""))[:64],
            "reply_to_id": field(message, "reply_to_id")}


def selected_context(messages, target_id: int, *, previous: int = 30, following: int = 5) -> list[dict]:
    """Bound the local AI window and require an unambiguous exact target ID."""
    if type(target_id) is not int:
        raise ReviewError("ID выбранного сообщения должен быть числом")
    if len(messages) > MAX_MESSAGES_FOR_REVIEW:
        raise ReviewError("Превышен размер переписки для просмотра")
    positions = [i for i, m in enumerate(messages) if field(m, "id") == target_id]
    if len(positions) != 1:
        raise ReviewError("Выбранное сообщение не найдено или ID повторяется")
    index = positions[0]
    begin = max(0, index - max(0, min(30, previous)))
    end = min(len(messages), index + 1 + max(0, min(5, following)))
    # Prefer nearest context, never remove the target. Then restore order.
    candidates = [index] + list(range(index-1, begin-1, -1)) + list(range(index+1, end))
    chosen: list[tuple[int, dict]] = []
    used = 0
    for pos in candidates:
        message = message_dict(messages[pos])
        if not message["text"].strip():
            continue
        size = len(message["text"]) + len(message["who"]) + 80
        if used + size > MAX_CONTEXT_CHARS:
            if pos == index:
                raise ReviewError("Одна выбранная реплика слишком длинная для анализа")
            continue
        used += size
        chosen.append((pos, message))
    if not any(position == index for position, _ in chosen):
        raise ReviewError("Нет текстовой реплики для анализа")
    context = [dict(id=m["id"], who=m["who"], text=m["text"]) for _, m in sorted(chosen)]
    if len({m["id"] for m in context}) != len(context):
        raise ReviewError("Повторяющийся ID в выбранном контексте")
    return context


def validated_rating(raw: str | dict, context: list[dict], target_id: int) -> dict:
    """Strictly validate five-field model output and evidence; never infer missing facts."""
    if isinstance(raw, str):
        if len(raw) > 16_000:
            raise ReviewError("Ответ модели превышает безопасный размер")
        try:
            data = json.loads(raw)
        except ValueError:
            raise ReviewError("Модель вернула не JSON") from None
    else:
        data = raw
    if not isinstance(data, dict) or set(data) != REQUIRED:
        raise ReviewError("Нужно ровно пять полей оценки v4")
    if type(data["target_message_id"]) is not int or data["target_message_id"] != target_id:
        raise ReviewError("Модель оценила другое сообщение")
    target = next((m for m in context if m["id"] == target_id), None)
    if not target or data["author"] != target["who"]:
        raise ReviewError("Модель перепутала автора")
    if data["category"] not in CATEGORIES:
        raise ReviewError("Неизвестная категория")
    evidence = data["evidence_ids"]
    available = {m["id"] for m in context} - {target_id}
    if (not isinstance(evidence, list) or len(evidence) > 3 or
            any(type(n) is not int or n not in available for n in evidence) or
            len(evidence) != len(set(evidence))):
        raise ReviewError("Некорректные ссылки на сообщения контекста")
    if data["category"] == "none" and evidence:
        raise ReviewError("Для none список подтверждений должен быть пустым")
    explanation = data["explanation"]
    if not isinstance(explanation, str) or not 1 <= len(explanation.strip()) <= 500:
        raise ReviewError("Объяснение должно быть кратким")
    return dict(data)


def context_fingerprint(context: list[dict]) -> str:
    return hashlib.sha256(json.dumps(context, ensure_ascii=False,
                                    sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def chat_key(chat) -> str:
    # The cache never stores raw Telegram names, usernames, or message texts.
    raw = str(field(chat, "id", "")) + "|" + str(field(chat, "title", ""))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def import_fingerprint(chat) -> str:
    """Stable version fingerprint; invalidates all ratings after edits/deletions."""
    data = [(field(m, "id"), field(m, "author", ""), field(m, "text", ""))
            for m in field(chat, "messages", [])]
    return hashlib.sha256(json.dumps(data, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


class RatingStore:
    """Encrypted with Windows user DPAPI, metadata-only (not a chat archive)."""
    def __init__(self, path: Path | None = None):
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Briilliant" / "product"
        self.path = path or base / "ratings.dpapi"
        self.data = {"version": 1, "ratings": {}}
        if self.path.is_file():
            try:
                self.data = json.loads(self._crypt(self.path.read_bytes(), decrypt=True))
                if self.data.get("version") != 1 or not isinstance(self.data.get("ratings"), dict):
                    raise ValueError("bad schema")
            except Exception as exc:
                raise ReviewError("Не удалось расшифровать локальные оценки; файл сохранён без изменений") from exc

    @staticmethod
    def _crypt(blob: bytes, decrypt: bool = False) -> bytes:
        if sys.platform != "win32":
            raise ReviewError("Зашифрованный кэш доступен только на Windows")
        root = Path(os.environ.get("BRILLIANT_PROJECT_ROOT") or Path(__file__).resolve().parents[1])
        folder = str(root / "cloud-research" / "windows-siwc")
        if folder not in sys.path:
            sys.path.insert(0, folder)
        from siwc_windows import windows_protect
        return windows_protect(blob, decrypt=decrypt)

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        content = json.dumps(self.data, ensure_ascii=False, separators=(",", ":")).encode()
        cipher = self._crypt(content)
        temporary = self.path.with_name(self.path.name + ".tmp")
        try:
            with temporary.open("wb") as file:
                file.write(cipher)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, self.path)
        finally:
            if temporary.exists():
                temporary.unlink()

    def get(self, chat, message_id: int, *, import_hash: str | None = None) -> dict | None:
        item = self.data["ratings"].get(chat_key(chat), {}).get(str(message_id))
        if item and item.get("import_hash") == (import_hash or import_fingerprint(chat)):
            return dict(item)
        return None

    def put(self, chat, message_id: int, rating: dict, *, source: str, model: str):
        if source not in {"manual", "local", "cloud"}:
            raise ReviewError("Неизвестный источник оценки")
        bucket = self.data["ratings"].setdefault(chat_key(chat), {})
        bucket[str(message_id)] = {
            "category": rating["category"], "explanation": rating["explanation"][:500],
            "evidence_ids": list(rating["evidence_ids"]), "source": source,
            "model": model[:100], "import_hash": import_fingerprint(chat),
            "at": datetime.now(timezone.utc).isoformat(),
        }
        self.save()

    def clear_chat(self, chat):
        self.data["ratings"].pop(chat_key(chat), None)
        self.save()

    def clear_all(self):
        self.data["ratings"].clear()
        self.save()


def export_reviews(chat, store: RatingStore, dest: Path, *, anonymize: bool = False):
    """User-selected export only; no automatic output and no network."""
    entries = []
    messages = field(chat, "messages", [])
    version = import_fingerprint(chat)
    aliases: dict[str, str] = {}
    for message in messages:
        item = store.get(chat, field(message, "id"), import_hash=version)
        if item is None:
            continue
        author = field(message, "author", "")
        if anonymize:
            if author not in aliases:
                aliases[author] = f"Участник {len(aliases)+1}"
            author = aliases[author]
        entries.append({"message_id": field(message, "id"), "author": author,
                        "message": field(message, "text", ""), "category": item["category"],
                        "explanation": item["explanation"], "evidence_ids": item["evidence_ids"],
                        "source": item["source"], "model": item["model"]})
    if not entries:
        raise ReviewError("В этом чате пока нет сохранённых оценок")
    if dest.suffix.lower() == ".json":
        payload = json.dumps({"title": "БРИИИЛИАНТ: разбор переписки",
                              "reviews": entries, "subjective": True}, ensure_ascii=False, indent=2)
    elif dest.suffix.lower() in {".html", ".htm"}:
        items = []
        for item in entries:
            sym, label, color = CATEGORIES[item["category"]]
            items.append("<article><div><b style='color:%s'>%s %s</b> · %s</div><p>%s</p><small>%s</small></article>" % (
                color, html.escape(sym), html.escape(label), html.escape(str(item["author"])),
                html.escape(str(item["message"])), html.escape(item["explanation"])))
        payload = ("<!doctype html><html lang='ru'><meta charset='utf-8'><title>БРИИИЛИАНТ</title>"
                   "<style>body{background:#121a24;color:#eaf1fa;font:16px system-ui;max-width:780px;margin:40px auto}"
                   "article{background:#202c3b;border-radius:12px;padding:18px;margin:15px 0}"
                   "p{white-space:pre-wrap}small{color:#a1b2c5}</style><h1>БРИИИЛИАНТ</h1>"
                   "<p>Субъективный развлекательный разбор, не оценка людей.</p>" + "".join(items) + "</html>")
    else:
        raise ReviewError("Поддерживается экспорт .json и .html")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(payload, encoding="utf-8")
    return len(entries)


def select_moments(messages, *, density: str = "обычно") -> list[int]:
    """Offer *candidates*, never pretend heuristic selection is AI rating."""
    spacing = {"редко": 30, "обычно": 20, "часто": 12}.get(density, 20)
    candidates: list[int] = []
    last = -spacing
    for i, msg in enumerate(messages):
        content = field(msg, "text", "")
        if len(content.strip()) < 4:
            continue
        signals = ("?", "!", "прости", "спасибо", "почему", "давай", "соглас", "не понял", "не понял")
        if any(s in content.lower() for s in signals) and i - last >= spacing:
            candidates.append(field(msg, "id"))
            last = i
    return candidates[:150]
