"""Synthetic, offline tests for Telegram Desktop and manual text import."""

import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app_core
import telegram_import as importer


class TelegramExportTests(unittest.TestCase):
    def test_single_chat_entities_reply_edit_service_and_media(self):
        data = {
            "name": "Тестовый чат",
            "type": "personal_chat",
            "id": 123456,
            "messages": [
                {"id": 1, "type": "message", "date": "2026-12-11T10:00:00",
                 "from": "Аня", "text": [
                     {"type": "plain", "text": "Привет "},
                     {"type": "text_link", "text": "мир", "href": "https://example.invalid"},
                     "!", {"type": "bold", "text": [{"text": " 🙂"}]},
                 ]},
                {"id": 2, "type": "message", "date": "2026-12-11T10:01:00",
                 "edited": "2026-12-11T10:02:00", "from": "Борис",
                 "reply_to_message_id": "1", "text": "Ответ: да!", "photo": "private/photo.jpg"},
                {"id": 3, "type": "service", "date": "2026-12-11T10:03:00",
                 "actor": "Аня", "action": "join_group_by_link", "text": "служебный текст"},
                {"id": 4, "type": "message", "from": "Аня", "photo": "private/only-photo.jpg"},
                {"id": 5, "type": "message", "from_id": "user77",
                 "date_unixtime": "1797000000", "reply_to": {"id": 2},
                 "text_entities": [{"type": "plain", "text": "Подтверждаю"}]},
            ],
        }
        chats = importer.parse_export_data(data)
        self.assertEqual(len(chats), 1)
        chat = chats[0]
        self.assertEqual((chat.title, chat.id), ("Тестовый чат", 123456))
        self.assertEqual([m.id for m in chat.messages], [1, 2, 5])
        self.assertEqual(chat.messages[0].text, "Привет мир! 🙂")
        self.assertEqual(chat.messages[1].reply_to_id, 1)
        self.assertEqual(chat.messages[1].date, "2026-12-11T10:01:00")
        self.assertEqual(chat.messages[2].author, "user77")
        self.assertEqual(chat.messages[2].date, "1797000000")
        self.assertEqual(chat.messages[2].reply_to_id, 2)
        self.assertNotIn("example.invalid", chat.messages[0].text)
        self.assertNotIn("private/", repr(chat))

    def test_account_export_chats_list_and_empty_chat(self):
        data = {"chats": {"about": "Telegram export", "list": [
            {"name": "Первый", "type": "personal_chat", "id": 10,
             "messages": [{"id": 1, "type": "message", "from": "A", "text": "Текст"}]},
            {"title": "Второй", "id": "group-20", "messages": []},
        ]}}
        chats = importer.parse_export_data(data)
        self.assertEqual([(c.title, c.id, len(c.messages)) for c in chats],
                         [("Первый", 10, 1), ("Второй", "group-20", 0)])

    def test_message_dataclass_is_compatible_with_product_context(self):
        chat = importer.parse_export_data({"messages": [
            {"id": 7, "type": "message", "from": "Аня", "date": "2026-12-11", "text": "Привет"}
        ]})[0]
        self.assertEqual(app_core.message_dict(chat.messages[0]), {
            "id": 7, "who": "Аня", "text": "Привет", "date": "2026-12-11", "reply_to_id": None,
        })

    def test_alternate_chat_list_shape(self):
        chats = importer.parse_export_data({"chats": [
            {"name": "Один", "id": 1, "messages": []},
            {"name": "Два", "id": 2, "messages": []},
        ]})
        self.assertEqual([chat.title for chat in chats], ["Один", "Два"])

    def test_media_caption_is_text_and_service_or_media_only_is_skipped(self):
        chat = importer.parse_export_data({"name": "Медиа", "id": 4, "messages": [
            {"id": 1, "type": "message", "from": "А", "text": "Подпись к фото", "photo": "x.jpg"},
            {"id": 2, "type": "message", "from": "А", "photo": "x.jpg"},
            {"id": 3, "type": "service", "text": "Событие"},
        ]})[0]
        self.assertEqual([(m.id, m.text) for m in chat.messages], [(1, "Подпись к фото")])

    def test_safe_ui_sanitization_keeps_emoji_joiners_and_line_breaks(self):
        source = "A\x00B\x1b[31mC\x1b[0m\u202eD\nсемья 👨‍👩‍👧‍👦"
        chat = importer.parse_export_data({"messages": [
            {"id": 1, "type": "message", "from": "  А\u202eня  ", "text": source}
        ]})[0]
        self.assertEqual(chat.messages[0].author, "Аня")
        self.assertEqual(chat.messages[0].text, "ABCD\nсемья 👨‍👩‍👧‍👦")

    def test_lengths_are_bounded(self):
        long_text = "x" * (importer.MAX_MESSAGE_CHARS + 100)
        chat = importer.parse_export_data({"messages": [
            {"id": 1, "type": "message", "from": "A" * 500, "text": long_text}
        ]})[0]
        self.assertEqual(len(chat.messages[0].text), importer.MAX_MESSAGE_CHARS)
        self.assertEqual(len(chat.messages[0].author), importer.MAX_AUTHOR_CHARS)
        self.assertEqual(len(chat.title), len("Диалог 1"))

    def test_invalid_text_message_id_and_duplicate_ids_are_rejected(self):
        with self.assertRaises(importer.TelegramImportError):
            importer.parse_export_data({"messages": [
                {"id": True, "type": "message", "from": "A", "text": "Текст"}
            ]})
        with self.assertRaises(importer.TelegramImportError):
            importer.parse_export_data({"messages": [
                {"id": 1, "type": "message", "from": "A", "text": "Раз"},
                {"id": "1", "type": "message", "from": "Б", "text": "Два"},
            ]})

    def test_bad_reply_reference_is_ignored(self):
        chat = importer.parse_export_data({"messages": [
            {"id": 1, "type": "message", "from": "A", "text": "Текст", "reply_to_message_id": True}
        ]})[0]
        self.assertIsNone(chat.messages[0].reply_to_id)

    def test_invalid_export_shapes_are_rejected(self):
        for data in ([], {}, {"chats": {"list": "wrong"}}, {"messages": "wrong"}):
            with self.subTest(data=data), self.assertRaises(importer.TelegramImportError):
                importer.parse_export_data(data)

    def test_chat_and_message_count_limits(self):
        too_many_chats = {"chats": {"list": [{}] * (importer.MAX_CHATS + 1)}}
        with self.assertRaises(importer.TelegramImportError):
            importer.parse_export_data(too_many_chats)
        too_many_messages = {"messages": [{}] * (importer.MAX_MESSAGES_PER_CHAT + 1)}
        with self.assertRaises(importer.TelegramImportError):
            importer.parse_export_data(too_many_messages)

    def test_entity_count_limit(self):
        parts = [""] * (importer.MAX_TEXT_PARTS + 1)
        with self.assertRaises(importer.TelegramImportError):
            importer.parse_export_data({"messages": [
                {"id": 1, "type": "message", "from": "A", "text": parts}
            ]})


class SelectedFileTests(unittest.TestCase):
    def test_loads_only_the_passed_file_and_accepts_utf8_bom(self):
        data = {"name": "Выбранный", "id": 9, "messages": [
            {"id": 1, "type": "message", "from": "А", "text": "Привет"}
        ]}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "result.json"
            path.write_bytes(b"\xef\xbb\xbf" + json.dumps(data, ensure_ascii=False).encode("utf-8"))
            chats = importer.load_telegram_export(path)
        self.assertEqual(chats[0].title, "Выбранный")
        self.assertEqual(chats[0].messages[0].text, "Привет")

    def test_file_size_and_max_bytes_are_enforced(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "large.json"
            path.write_text('{"messages":[]}', encoding="utf-8")
            with self.assertRaises(importer.TelegramImportError):
                importer.load_telegram_export(path, max_bytes=5)
            for value in (0, -1, True, importer.MAX_IMPORT_BYTES + 1):
                with self.subTest(max_bytes=value), self.assertRaises(importer.TelegramImportError):
                    importer.load_telegram_export(path, max_bytes=value)

    def test_invalid_encoding_json_and_missing_file_are_clear_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bad.json"
            path.write_bytes(b"\xff\xfe\xff")
            with self.assertRaises(importer.TelegramImportError):
                importer.load_telegram_export(path)
            path.write_text("{broken", encoding="utf-8")
            with self.assertRaises(importer.TelegramImportError):
                importer.load_telegram_export(path)
            with self.assertRaises(importer.TelegramImportError):
                importer.load_telegram_export(Path(folder) / "missing.json")

    def test_duplicate_json_object_keys_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "duplicate.json"
            path.write_text('{"name":"one","name":"two","messages":[]}', encoding="utf-8")
            with self.assertRaisesRegex(importer.TelegramImportError, "повторяющееся"):
                importer.load_telegram_export(path)


class ManualTextTests(unittest.TestCase):
    def test_parses_lines_and_preserves_colons_in_message(self):
        chat = importer.parse_manual_text("Аня: Привет!\n\nБорис: Встречаемся в 18:30?\nАня: Да.")
        self.assertEqual(chat.title, "Вставленный диалог")
        self.assertTrue(chat.id.startswith("manual-"))
        self.assertEqual([(m.id, m.author, m.text, m.date, m.reply_to_id) for m in chat.messages], [
            (1, "Аня", "Привет!", "", None),
            (2, "Борис", "Встречаемся в 18:30?", "", None),
            (3, "Аня", "Да.", "", None),
        ])

    def test_manual_text_is_plain_and_never_evaluated(self):
        payload = '__import__("pathlib").Path("should-not-exist").touch()'
        chat = importer.parse_manual_text("Автор: " + payload)
        self.assertEqual(chat.messages[0].text, payload)

    def test_manual_chat_ids_are_stable_for_same_content_and_distinct_for_other_content(self):
        first = importer.parse_manual_text("А: один")
        same = importer.parse_manual_text("А: один")
        other = importer.parse_manual_text("А: другой")
        self.assertEqual(first.id, same.id)
        self.assertNotEqual(first.id, other.id)

    def test_manual_input_validation_and_limits(self):
        for value in ("", "   ", "без разделителя", "Имя:", ":текст", None):
            with self.subTest(value=value), self.assertRaises(importer.TelegramImportError):
                importer.parse_manual_text(value)
        with self.assertRaises(importer.TelegramImportError):
            importer.parse_manual_text("А: текст\n" * (importer.MAX_MANUAL_MESSAGES + 1))
        with self.assertRaises(importer.TelegramImportError):
            importer.parse_manual_text("А: " + "x" * importer.MAX_MANUAL_CHARS)

    def test_manual_fields_are_sanitized_and_bounded(self):
        chat = importer.parse_manual_text("А" * 200 + ": " + "т" * 3_000 + "\x00")
        self.assertEqual(len(chat.messages[0].author), importer.MAX_AUTHOR_CHARS)
        self.assertEqual(len(chat.messages[0].text), importer.MAX_MESSAGE_CHARS)
        self.assertNotIn("\x00", chat.messages[0].text)


if __name__ == "__main__":
    unittest.main()
