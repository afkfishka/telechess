"""Offline, user-selected Telegram Desktop JSON and manual-text import.

This module never searches for Telegram data, opens the installed Telegram
client, or makes network requests. It reads only the path explicitly passed by
the GUI and keeps only normalized text fields in memory.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import re
import unicodedata


MAX_IMPORT_BYTES = 25_000_000
MAX_CHATS = 200
MAX_TOTAL_MESSAGES = 100_000
MAX_MESSAGES_PER_CHAT = 100_000
MAX_MESSAGE_CHARS = 2_500
MAX_AUTHOR_CHARS = 120
MAX_TITLE_CHARS = 160
MAX_DATE_CHARS = 64
MAX_TEXT_PARTS = 4_096
MAX_MANUAL_CHARS = 100_000
MAX_MANUAL_MESSAGES = 250

_ANSI_ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_BIDI_CONTROLS = {
    "\u061c", "\u200e", "\u200f", "\u202a", "\u202b", "\u202c",
    "\u202d", "\u202e", "\u2066", "\u2067", "\u2068", "\u2069",
    "\u206a", "\u206b", "\u206c", "\u206d", "\u206e", "\u206f",
}
_SAFE_JOINERS = {"\u200c", "\u200d"}


class TelegramImportError(ValueError):
    """The selected export or pasted conversation cannot be imported safely."""


@dataclass(slots=True)
class Message:
    id: int
    author: str
    text: str
    date: str = ""
    reply_to_id: int | None = None


@dataclass(slots=True)
class Chat:
    title: str
    id: int | str
    messages: list[Message] = field(default_factory=list)


def _display_text(value: str, limit: int, *, one_line: bool = False) -> str:
    """Remove display-hostile controls while preserving ordinary Unicode/emoji."""
    value = value[:max(limit * 4, limit)]
    value = unicodedata.normalize("NFC", _ANSI_ESCAPE.sub("", value))
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = value.replace("\u2028", "\n").replace("\u2029", "\n")
    kept = []
    for char in value:
        code = ord(char)
        if char in _BIDI_CONTROLS or 0xD800 <= code <= 0xDFFF:
            continue
        category = unicodedata.category(char)
        if category == "Cc" and char not in "\n\t":
            continue
        if category == "Cf" and char not in _SAFE_JOINERS:
            continue
        kept.append(char)
    cleaned = "".join(kept)
    if one_line:
        cleaned = " ".join(cleaned.split())
    else:
        cleaned = cleaned.strip()
    return cleaned[:limit]


def _scalar_text(value, *, fallback: str = "") -> str:
    if isinstance(value, str):
        return value
    if type(value) is int:
        return str(value)
    return fallback


def _flatten_text(value) -> str:
    """Read only textual entity payloads; ignore URLs, filenames and metadata."""
    pieces: list[str] = []
    visited = 0
    length = 0

    def visit(part, depth: int) -> None:
        nonlocal visited, length
        visited += 1
        if visited > MAX_TEXT_PARTS or depth > 8:
            raise TelegramImportError("Слишком много или слишком глубоко вложенных текстовых элементов")
        if length >= MAX_MESSAGE_CHARS:
            return
        if isinstance(part, str):
            chunk = part[:MAX_MESSAGE_CHARS - length]
            pieces.append(chunk)
            length += len(chunk)
        elif isinstance(part, list):
            for child in part:
                if length >= MAX_MESSAGE_CHARS:
                    break
                visit(child, depth + 1)
        elif isinstance(part, dict):
            # Telegram entities carry visible content in `text`; `href`, ids,
            # media paths and every other field are deliberately ignored.
            if "text" in part:
                visit(part["text"], depth + 1)

    if isinstance(value, (str, list, dict)):
        visit(value, 0)
    return "".join(pieces)


def _message_id(value, *, required: bool = True) -> int | None:
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and len(value) <= 20 and value.isascii() and value.isdecimal():
        return int(value)
    if required:
        raise TelegramImportError("У текстового сообщения отсутствует корректный числовой id")
    return None


def _reply_id(raw: dict) -> int | None:
    value = raw.get("reply_to_message_id")
    if value is None:
        value = raw.get("reply_to")
        if isinstance(value, dict):
            value = value.get("message_id", value.get("id"))
    return _message_id(value, required=False)


def _chat_id(value, index: int) -> int | str:
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str):
        value = _display_text(value, MAX_TITLE_CHARS, one_line=True)
        if value:
            return value
    if value is None:
        return f"export-chat-{index}"
    raise TelegramImportError(f"У диалога {index} некорректный id")


def _parse_message(raw: dict) -> Message | None:
    if raw.get("type", "message") != "message":
        return None

    raw_text = raw.get("text")
    if raw_text in (None, "", []):
        raw_text = raw.get("text_entities")
    content = _display_text(_flatten_text(raw_text), MAX_MESSAGE_CHARS)
    # Text captions remain useful; media-only messages are omitted.
    if not content:
        return None

    message_id = _message_id(raw.get("id"))
    author_value = raw.get("from")
    if isinstance(author_value, dict):
        author_value = author_value.get("name")
    author = _display_text(_scalar_text(author_value), MAX_AUTHOR_CHARS, one_line=True)
    if not author:
        author = _display_text(_scalar_text(raw.get("from_id")), MAX_AUTHOR_CHARS, one_line=True)
    if not author:
        author = "Неизвестный отправитель"

    date_value = raw.get("date")
    if date_value is None:
        date_value = raw.get("date_unixtime")
    date = _display_text(_scalar_text(date_value), MAX_DATE_CHARS, one_line=True)
    return Message(id=message_id, author=author, text=content, date=date,
                   reply_to_id=_reply_id(raw))


def _parse_chat(raw: dict, index: int, total_so_far: int) -> tuple[Chat, int]:
    if not isinstance(raw, dict):
        raise TelegramImportError(f"Элемент списка диалогов {index} должен быть объектом JSON")
    raw_messages = raw.get("messages", [])
    if not isinstance(raw_messages, list):
        raise TelegramImportError(f"Список сообщений диалога {index} имеет неверный формат")
    if len(raw_messages) > MAX_MESSAGES_PER_CHAT:
        raise TelegramImportError(f"В диалоге {index} слишком много сообщений (лимит {MAX_MESSAGES_PER_CHAT})")
    if total_so_far + len(raw_messages) > MAX_TOTAL_MESSAGES:
        raise TelegramImportError(f"В экспорте слишком много сообщений (лимит {MAX_TOTAL_MESSAGES})")

    title = _display_text(_scalar_text(raw.get("title")), MAX_TITLE_CHARS, one_line=True)
    if not title:
        title = _display_text(_scalar_text(raw.get("name")), MAX_TITLE_CHARS, one_line=True)
    if not title:
        title = f"Диалог {index}"
    chat_id = _chat_id(raw.get("id"), index)

    messages: list[Message] = []
    seen_ids: set[int] = set()
    for item in raw_messages:
        if not isinstance(item, dict):
            continue
        message = _parse_message(item)
        if message is None:
            continue
        if message.id in seen_ids:
            raise TelegramImportError(f"В диалоге «{title}» повторяется id сообщения {message.id}")
        seen_ids.add(message.id)
        messages.append(message)

    return Chat(title=title, id=chat_id, messages=messages), total_so_far + len(raw_messages)


def parse_export_data(data: dict) -> list[Chat]:
    """Normalize a Telegram Desktop single-chat or account chat-list export."""
    if not isinstance(data, dict):
        raise TelegramImportError("Корень Telegram JSON должен быть объектом")

    if isinstance(data.get("messages"), list):
        raw_chats = [data]
    else:
        container = data.get("chats")
        if isinstance(container, dict):
            raw_chats = container.get("list")
        elif isinstance(container, list):
            raw_chats = container
        else:
            raw_chats = data.get("list")
        if not isinstance(raw_chats, list):
            raise TelegramImportError("Не найден список диалогов Telegram Desktop (chats.list)")

    if len(raw_chats) > MAX_CHATS:
        raise TelegramImportError(f"Слишком много диалогов (лимит {MAX_CHATS})")

    chats: list[Chat] = []
    total = 0
    for index, raw_chat in enumerate(raw_chats, 1):
        chat, total = _parse_chat(raw_chat, index, total)
        chats.append(chat)
    return chats


def load_telegram_export(path: Path, *, max_bytes: int = MAX_IMPORT_BYTES) -> list[Chat]:
    """Read one explicitly selected JSON file, with a hard 25 MB input ceiling."""
    if type(max_bytes) is not int or not 1 <= max_bytes <= MAX_IMPORT_BYTES:
        raise TelegramImportError(f"max_bytes должен быть от 1 до {MAX_IMPORT_BYTES}")
    try:
        selected_path = Path(path)
        if not selected_path.is_file():
            raise TelegramImportError("Выбери обычный JSON-файл")
        with selected_path.open("rb") as source:
            payload = source.read(max_bytes + 1)
    except TelegramImportError:
        raise
    except (OSError, TypeError, ValueError) as exc:
        raise TelegramImportError(f"Не удалось прочитать выбранный JSON-файл: {exc}") from None
    if len(payload) > max_bytes:
        raise TelegramImportError(f"Файл превышает лимит импорта {max_bytes:,} байт")
    try:
        decoded = payload.decode("utf-8-sig")
        data = json.loads(decoded, object_pairs_hook=_unique_json_object)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        raise TelegramImportError("Файл не является корректным UTF-8 JSON Telegram Desktop") from None
    return parse_export_data(data)


def parse_manual_text(text: str) -> Chat:
    """Parse user-pasted `Имя: текст` lines; input is always treated as plain text."""
    if not isinstance(text, str):
        raise TelegramImportError("Для ручного ввода нужен обычный текст")
    if len(text) > MAX_MANUAL_CHARS:
        raise TelegramImportError(f"Ручной текст превышает лимит {MAX_MANUAL_CHARS:,} символов")

    messages: list[Message] = []
    for line_number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        author_part, separator, body_part = line.partition(":")
        if not separator:
            raise TelegramImportError(f"Строка {line_number}: ожидается формат «Имя: текст»")
        author = _display_text(author_part, MAX_AUTHOR_CHARS, one_line=True)
        body = _display_text(body_part, MAX_MESSAGE_CHARS)
        if not author or not body:
            raise TelegramImportError(f"Строка {line_number}: укажи имя и текст реплики")
        if len(messages) >= MAX_MANUAL_MESSAGES:
            raise TelegramImportError(f"Ручной диалог превышает лимит {MAX_MANUAL_MESSAGES} сообщений")
        messages.append(Message(id=len(messages) + 1, author=author, text=body))

    if not messages:
        raise TelegramImportError("Вставь хотя бы одну реплику в формате «Имя: текст»")
    fingerprint = "\n".join(f"{message.author}\0{message.text}" for message in messages)
    manual_id = "manual-" + hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()[:20]
    return Chat(title="Вставленный диалог", id=manual_id, messages=messages)


def _unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise TelegramImportError("JSON содержит повторяющееся имя поля")
        result[key] = value
    return result
