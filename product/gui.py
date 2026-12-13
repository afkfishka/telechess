"""БРИИИЛИАНТ Desktop: local-first Telegram export conversation review.

No Telegram account/installed-client access. No automatic cloud transmissions.
Import happens only after a local file selection or explicit paste action.
"""
from __future__ import annotations

from datetime import datetime
import io
import json
from pathlib import Path
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
from types import SimpleNamespace

from app_core import (CATEGORIES, RatingStore, ReviewError, chat_key, export_reviews,
                      field, message_dict, selected_context, select_moments, import_fingerprint)


BG = "#111824"
PANEL = "#182333"
PANEL_ALT = "#202c3d"
LINE = "#2e3b4e"
FG = "#f1f3f8"
MUTED = "#9aaec4"
ACCENT = "#8ab5ff"
GOLD = "#ddbe80"
RED = "#df8a8b"


def demo_chat():
    samples = [
        ("Илья", "Привет! Мы завтра встречаемся?"),
        ("Маша", "Да, но у меня всего час."),
        ("Илья", "Тогда давай рядом с университетом."),
        ("Маша", "Отлично, а во сколько?"),
        ("Илья", "В четыре удобно?"),
        ("Маша", "Могу чуть позже — к половине пятого."),
        ("Илья", "Без проблем, встречаемся у входа."),
        ("Маша", "Кстати, ты захватишь конспект?"),
        ("Илья", "Да, взял с собой."),
        ("Маша", "Спасибо! Ты меня выручил."),
        ("Илья", "Что будем делать после пар?"),
        ("Маша", "Можно просто прогуляться."),
        ("Илья", "Супер! И кофе возьмём."),
    ]
    return SimpleNamespace(id="demo-fictional-2026", title="Пример · вымышленный диалог",
                           messages=[SimpleNamespace(id=i+1, author=a, text=t, date="",
                                                     reply_to_id=None) for i, (a, t) in enumerate(samples)])


def simple_manual_chat(raw: str):
    """Fallback manual parser when the optional import adapter is not loaded."""
    lines = raw.splitlines()
    messages = []
    for line in lines:
        if not line.strip():
            continue
        if ":" not in line:
            raise ReviewError("Каждую строку пиши в формате «Имя: текст»")
        author, text = line.split(":", 1)
        if not 1 <= len(author.strip()) <= 120 or not text.strip():
            raise ReviewError("Нужны имя отправителя и текст после двоеточия")
        messages.append(SimpleNamespace(id=len(messages)+1, author=author.strip(),
                                        text=text.strip()[:2500], date="", reply_to_id=None))
        if len(messages) > 250:
            raise ReviewError("Для ручного ввода ограничение — 250 сообщений")
    if not messages:
        raise ReviewError("Вставь хотя бы одну реплику")
    return SimpleNamespace(id="manual-" + str(hash(raw)), title="Вставленный диалог", messages=messages)


class BrilliantApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("БРИИИЛИАНТ · разбор переписок")
        self.geometry("1390x845")
        self.minsize(1060, 670)
        self.configure(background=BG)
        self.protocol("WM_DELETE_WINDOW", self.close)

        self.chats = []
        self.current = None
        self.selected_id = None
        self.chat_allowed: set[str] = set()
        self.cloud_allowed: set[str] = set()
        self.cancel_event = None
        self.busy = False
        self.pending = queue.Queue()
        self.models: list[str] = []
        self.filtered_ids: list[int] = []
        self._selected_cache = {}
        try:
            self.store = RatingStore()
            self.cache_error = None
        except ReviewError as exc:
            self.store = None
            self.cache_error = str(exc)
        self.style()
        self.widgets()
        self.after(100, self.poll_events)
        self.bind("<Control-o>", lambda _: self.import_json())
        self.bind("<Control-e>", lambda _: self.export_chat())
        self.bind("<Escape>", lambda _: self.cancel())
        self.show_demo()
        if self.cache_error:
            self.set_status(self.cache_error, error=True)

    def style(self):
        st = ttk.Style(self)
        st.theme_use("clam")
        st.configure("TFrame", background=BG)
        st.configure("Panel.TFrame", background=PANEL)
        st.configure("Pane.TFrame", background=PANEL_ALT)
        st.configure("TLabel", foreground=FG, background=BG, font=("Segoe UI", 10))
        st.configure("Muted.TLabel", foreground=MUTED, background=BG, font=("Segoe UI", 9))
        st.configure("Panel.TLabel", foreground=FG, background=PANEL, font=("Segoe UI", 10))
        st.configure("Small.Panel.TLabel", foreground=MUTED, background=PANEL, font=("Segoe UI", 9))
        st.configure("Title.TLabel", foreground=FG, background=BG, font=("Segoe UI", 22, "bold"))
        st.configure("Section.TLabel", foreground=FG, background=PANEL, font=("Segoe UI", 12, "bold"))
        st.configure("TButton", foreground=FG, background=PANEL_ALT, borderwidth=0,
                     font=("Segoe UI", 9), padding=(12, 8))
        st.map("TButton", background=[("active", "#31465b")], foreground=[("disabled", "#738399")])
        st.configure("Primary.TButton", foreground="#091623", background=ACCENT,
                     font=("Segoe UI", 10, "bold"), padding=(12, 9))
        st.map("Primary.TButton", background=[("active", "#a9cbff"), ("disabled", "#415571")])
        st.configure("TCombobox", fieldbackground=PANEL_ALT, background=PANEL_ALT, foreground=FG)
        st.map("TCombobox", fieldbackground=[("readonly", PANEL_ALT)], foreground=[("readonly", FG)])
        st.configure("TEntry", fieldbackground=PANEL_ALT, foreground=FG, insertcolor=FG)
        st.configure("TCheckbutton", background=PANEL, foreground=FG, font=("Segoe UI", 9))
        st.map("TCheckbutton", background=[("active", PANEL)])
        st.configure("Chat.Treeview", background=PANEL, fieldbackground=PANEL, foreground=FG,
                     rowheight=39, borderwidth=0, font=("Segoe UI", 10))
        st.configure("Chat.Treeview.Heading", background=PANEL_ALT, foreground=MUTED,
                     font=("Segoe UI", 9, "bold"), relief="flat")
        st.map("Chat.Treeview", background=[("selected", "#294766")], foreground=[("selected", "#ffffff")])
        st.configure("Vertical.TScrollbar", background="#42556b", troughcolor=PANEL)

    def heading(self, parent, text, *, size=12, subtitle=""):
        tk.Label(parent, text=text, bg=PANEL, fg=FG, font=("Segoe UI", size, "bold"),
                 anchor="w").pack(fill="x", pady=(0, 4))
        if subtitle:
            tk.Label(parent, text=subtitle, bg=PANEL, fg=MUTED, font=("Segoe UI", 9),
                     justify="left", wraplength=320, anchor="w").pack(fill="x", pady=(0, 13))

    def widgets(self):
        header = ttk.Frame(self, padding=(24, 15, 24, 15))
        header.pack(fill="x")
        ttk.Label(header, text="БРИИИЛИАНТ", style="Title.TLabel").pack(side="left")
        ttk.Label(header, text="  /  разбор диалогов · локально и конфиденциально",
                  style="Muted.TLabel").pack(side="left", padx=(10, 0), pady=(9, 0))
        ttk.Button(header, text="Обновить модели ChatGPT", command=self.load_models).pack(side="right", padx=(8, 0))
        ttk.Button(header, text="Проверить локальный ИИ", command=self.check_local).pack(side="right")

        line = tk.Frame(self, bg=LINE, height=1)
        line.pack(fill="x")
        body = ttk.Frame(self, padding=14)
        body.pack(fill="both", expand=True)

        sidebar = ttk.Frame(body, style="Panel.TFrame", width=255, padding=15)
        sidebar.pack(side="left", fill="y", padx=(0, 10))
        sidebar.pack_propagate(False)
        self.heading(sidebar, "ДИАЛОГИ", subtitle="Открываются только выбранные тобой файлы.")
        ttk.Button(sidebar, text="+ Импорт Telegram JSON", style="Primary.TButton",
                   command=self.import_json).pack(fill="x", pady=(2, 8))
        ttk.Button(sidebar, text="Вставить переписку", command=self.paste_chat).pack(fill="x", pady=3)
        ttk.Button(sidebar, text="Вымышленный пример", command=self.show_demo).pack(fill="x", pady=(3, 10))
        self.chat_list = tk.Listbox(sidebar, bg=PANEL_ALT, fg=FG, selectbackground="#325477",
                                    selectforeground=FG, activestyle="none", borderwidth=0,
                                    highlightthickness=0, font=("Segoe UI", 10), exportselection=False)
        self.chat_list.pack(fill="both", expand=True)
        self.chat_list.bind("<<ListboxSelect>>", self.select_chat)
        ttk.Button(sidebar, text="Закрыть выбранный диалог", command=self.close_chat).pack(fill="x", pady=(10, 8))
        tk.Label(sidebar, bg=PANEL, fg=MUTED,
                 text="Сообщения не сохраняются в приложении и не читаются из Telegram автоматически.",
                 wraplength=210, justify="left", font=("Segoe UI", 9)).pack(anchor="w")

        details = ttk.Frame(body, style="Panel.TFrame", width=346, padding=15)
        details.pack(side="right", fill="y", padx=(10, 0))
        details.pack_propagate(False)
        self.details_widgets(details)

        center = ttk.Frame(body, style="Panel.TFrame", padding=14)
        center.pack(side="left", fill="both", expand=True)
        title_row = ttk.Frame(center, style="Panel.TFrame")
        title_row.pack(fill="x", pady=(0, 8))
        self.chat_title = ttk.Label(title_row, text="Выбери диалог", style="Section.TLabel")
        self.chat_title.pack(anchor="w")
        self.chat_counter = ttk.Label(title_row, text="", style="Small.Panel.TLabel")
        self.chat_counter.pack(anchor="w", pady=(4, 0))

        options = ttk.Frame(center, style="Panel.TFrame")
        options.pack(fill="x", pady=(6, 8))
        self.chat_enabled_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(options, text="Разрешить анализ этого диалога",
                        variable=self.chat_enabled_var, command=self.toggle_chat).pack(side="left")
        self.mode = tk.StringVar(value="Моменты")
        self.mode_box = ttk.Combobox(options, width=17, state="readonly", textvariable=self.mode,
                                     values=["Выключено", "Моменты", "Все сообщения"])
        self.mode_box.pack(side="right")
        self.mode_box.bind("<<ComboboxSelected>>", lambda _: self.render_messages())
        filters = ttk.Frame(center, style="Panel.TFrame")
        filters.pack(fill="x", pady=(6, 9))
        ttk.Label(filters, text="Поиск", style="Panel.TLabel").pack(side="left", padx=(0, 7))
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(filters, textvariable=self.search_var)
        self.search_entry.pack(fill="x", expand=True, side="left")
        self.search_var.trace_add("write", lambda *_: self.render_messages())
        columns = ("id", "author", "text", "tag")
        region = ttk.Frame(center, style="Panel.TFrame")
        region.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(region, columns=columns, show="headings", style="Chat.Treeview", selectmode="browse")
        for key, text, width, stretch in (("id", "#", 58, False), ("author", "Отправитель", 132, False),
                                           ("text", "Сообщение", 335, True), ("tag", "Оценка", 80, False)):
            self.tree.heading(key, text=text)
            self.tree.column(key, width=width, minwidth=40, stretch=stretch,
                             anchor="w" if key != "tag" else "center")
        self.tree.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(region, orient="vertical", command=self.tree.yview)
        scroll.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.bind("<<TreeviewSelect>>", self.select_message)
        self.tree.tag_configure("suggest", foreground=ACCENT)
        for name, (_, _, color) in CATEGORIES.items():
            self.tree.tag_configure("label_" + name, foreground=color)
        self.display_notice = ttk.Label(center, text="", style="Small.Panel.TLabel")
        self.display_notice.pack(fill="x", pady=(7, 0))

        footer = ttk.Frame(self, padding=(22, 7, 22, 11))
        footer.pack(fill="x")
        self.status_label = ttk.Label(footer, text="Готово · никаких фоновых запросов", style="Muted.TLabel")
        self.status_label.pack(side="left", fill="x", expand=True)
        ttk.Label(footer, text="Оценки субъективны. Никого не ранжируем.", style="Muted.TLabel").pack(side="right")

    def details_widgets(self, parent):
        self.heading(parent, "ВЫБРАННЫЙ ХОД", subtitle="Оценивай конкретную реплику в видимом контексте.")
        self.selected_caption = ttk.Label(parent, text="Пока ничего не выбрано", style="Panel.TLabel")
        self.selected_caption.pack(anchor="w", pady=(0, 6))
        self.selected_text = tk.Text(parent, height=5, bg=PANEL_ALT, fg=FG, wrap="word", borderwidth=0,
                                     highlightthickness=0, font=("Segoe UI", 10), padx=11, pady=9)
        self.selected_text.pack(fill="x", pady=(0, 12))
        self.selected_text.configure(state="disabled")
        self.rating_label = tk.Label(parent, text="—  Нет оценки", bg=PANEL_ALT, fg=MUTED,
                                     padx=10, pady=9, anchor="w", font=("Segoe UI", 11, "bold"))
        self.rating_label.pack(fill="x")
        self.explanation = tk.Label(parent, text="Выбери реплику и источник оценки.", bg=PANEL,
                                    fg=MUTED, justify="left", wraplength=305, anchor="nw",
                                    font=("Segoe UI", 9))
        self.explanation.pack(fill="x", pady=(9, 6))
        self.evidence = tk.Label(parent, text="", bg=PANEL, fg=ACCENT, justify="left",
                                 wraplength=305, anchor="w", font=("Segoe UI", 9))
        self.evidence.pack(fill="x", pady=(0, 12))
        ttk.Separator(parent).pack(fill="x", pady=(0, 13))
        self.heading(parent, "РАЗОБРАТЬ РЕПЛИКУ", size=11)
        ttk.Button(parent, text="◉ Локальный ИИ · без отправки в сеть", style="Primary.TButton",
                   command=self.analyze_local).pack(fill="x", pady=(3, 8))
        self.endpoint = tk.StringVar(value="http://127.0.0.1:8080")
        endpoint = ttk.Entry(parent, textvariable=self.endpoint)
        endpoint.pack(fill="x", pady=(0, 9))
        ttk.Button(parent, text="Запустить локальную модель", command=self.start_model).pack(fill="x", pady=(0, 10))
        ttk.Button(parent, text="Остановить локальную модель", command=self.stop_model).pack(fill="x", pady=(0, 8))
        self.cloud_model = tk.StringVar(value="")
        self.cloud_box = ttk.Combobox(parent, textvariable=self.cloud_model, state="readonly")
        self.cloud_box.pack(fill="x", pady=(0, 5))
        self.cloud_opt_in = tk.BooleanVar(value=False)
        ttk.Checkbutton(parent, text="Разрешить облако для этого чата",
                        variable=self.cloud_opt_in, command=self.toggle_cloud).pack(anchor="w", pady=(0, 6))
        ttk.Button(parent, text="Разобрать через мой ChatGPT", command=self.analyze_cloud).pack(fill="x", pady=(0, 7))
        self.cancel_button = ttk.Button(parent, text="Остановить запрос", command=self.cancel, state="disabled")
        self.cancel_button.pack(fill="x", pady=(0, 11))
        ttk.Separator(parent).pack(fill="x", pady=(0, 9))
        ttk.Label(parent, text="Своя оценка (без ИИ)", style="Panel.TLabel").pack(anchor="w")
        self.manual_category = tk.StringVar(value="none")
        self.manual_box = ttk.Combobox(parent, textvariable=self.manual_category, state="readonly",
                                      values=list(CATEGORIES), width=35)
        self.manual_box.pack(fill="x", pady=(5, 5))
        self.manual_explain = ttk.Entry(parent)
        self.manual_explain.insert(0, "Моя личная оценка этой реплики.")
        self.manual_explain.pack(fill="x", pady=(0, 8))
        actions = ttk.Frame(parent, style="Panel.TFrame")
        actions.pack(fill="x", pady=(0, 9))
        ttk.Button(actions, text="Сохранить", command=self.save_manual).pack(side="left", expand=True, fill="x", padx=(0, 4))
        ttk.Button(actions, text="Не согласен / убрать", command=self.remove_rating).pack(side="right", expand=True, fill="x")
        ttk.Button(parent, text="Экспортировать разбор", command=self.export_chat).pack(fill="x", pady=(0, 5))
        ttk.Button(parent, text="Очистить локальные оценки чата", command=self.clear_ratings).pack(fill="x")

    def set_status(self, text: str, *, error=False):
        self.status_label.configure(text=text[:600], foreground=RED if error else MUTED)

    def show_demo(self):
        for i, chat in enumerate(self.chats):
            if field(chat, "id") == "demo-fictional-2026":
                self.chat_list.selection_clear(0, "end")
                self.chat_list.selection_set(i)
                self.open_chat(chat)
                return
        chat = demo_chat()
        self.append_chats([chat])

    def append_chats(self, chats):
        if not chats:
            raise ReviewError("В файле нет доступных текстовых диалогов")
        allowed = min(len(chats), 80)
        for chat in chats[:allowed]:
            if not field(chat, "messages", []):
                continue
            self.chats.append(chat)
            title = str(field(chat, "title", "Без названия"))[:38]
            self.chat_list.insert("end", "  " + title)
        if self.chats:
            i = len(self.chats)-1
            self.chat_list.selection_clear(0, "end")
            self.chat_list.selection_set(i)
            self.chat_list.see(i)
            self.open_chat(self.chats[i])

    def import_json(self):
        path = filedialog.askopenfilename(parent=self, title="Telegram Desktop → Экспорт истории → JSON",
                                           filetypes=[("Telegram JSON", "*.json"), ("Все файлы", "*.*")])
        if not path:
            return
        try:
            from telegram_import import load_telegram_export
            chats = load_telegram_export(Path(path))
            self.append_chats(chats)
            self.set_status(f"Импортировано {len(chats)} диалог(ов) локально. Анализ выключен до разрешения.")
        except Exception as exc:
            messagebox.showerror("Ошибка импорта", "Файл не загружен: " + str(exc)[:350], parent=self)

    def paste_chat(self):
        dialog = tk.Toplevel(self)
        dialog.title("Вставить сообщения")
        dialog.geometry("650x520")
        dialog.configure(bg=PANEL)
        dialog.transient(self)
        ttk.Label(dialog, text="Формат: одна реплика на строку — Имя: текст",
                  style="Section.TLabel").pack(padx=17, pady=12, anchor="w")
        content = scrolledtext.ScrolledText(dialog, bg=PANEL_ALT, fg=FG, insertbackground=FG,
                                           font=("Segoe UI", 11), wrap="word", padx=12, pady=10)
        content.pack(fill="both", expand=True, padx=15, pady=6)
        content.insert("1.0", "Илья: Встретимся завтра?\nМаша: Да, в четыре!\nИлья: Отлично, до встречи.")
        def finish():
            try:
                raw = content.get("1.0", "end-1c")
                if len(raw) > 100_000:
                    raise ReviewError("Слишком длинный текст для ручной вставки")
                try:
                    from telegram_import import parse_manual_text
                    chat = parse_manual_text(raw)
                except ImportError:
                    chat = simple_manual_chat(raw)
                self.append_chats([chat])
                dialog.destroy()
                self.set_status("Диалог вставлен локально. Перед анализом дай разрешение для чата.")
            except ReviewError as exc:
                messagebox.showerror("Ввод текста", str(exc), parent=dialog)
            except ValueError as exc:
                messagebox.showerror("Ввод текста", str(exc), parent=dialog)
        ttk.Button(dialog, text="Открыть диалог", style="Primary.TButton", command=finish).pack(pady=12)

    def select_chat(self, _=None):
        selection = self.chat_list.curselection()
        if selection and selection[0] < len(self.chats):
            self.open_chat(self.chats[selection[0]])

    def open_chat(self, chat):
        self.current = chat
        self.selected_id = None
        self.chat_title.configure(text=str(field(chat, "title", "Диалог"))[:80])
        self.chat_counter.configure(text=f"{len(field(chat, 'messages', []))} текстовых сообщений · исходник остаётся на диске")
        self.chat_enabled_var.set(chat_key(chat) in self.chat_allowed)
        self.cloud_opt_in.set(chat_key(chat) in self.cloud_allowed)
        self.render_messages()
        self.render_selected()
        children = self.tree.get_children()
        if children:
            self.tree.selection_set(children[0])
            self.selected_id = int(children[0])
            self.render_selected()

    def close_chat(self):
        if self.current is None:
            return
        current_key = chat_key(self.current)
        i = next((i for i, ch in enumerate(self.chats) if ch is self.current), None)
        if i is not None:
            self.chats.pop(i)
            self.chat_list.delete(i)
        self.chat_allowed.discard(current_key)
        self.cloud_allowed.discard(current_key)
        self.current = None
        self.selected_id = None
        self.chat_title.configure(text="Выбери диалог")
        for item in self.tree.get_children():
            self.tree.delete(item)
        self.render_selected()
        if self.chats:
            self.chat_list.selection_clear(0, "end")
            self.chat_list.selection_set(0)
            self.open_chat(self.chats[0])
        self.set_status("Диалог закрыт. Исходные сообщения не сохранялись в кэше.")

    def toggle_chat(self):
        if self.current is None:
            self.chat_enabled_var.set(False)
            return
        key = chat_key(self.current)
        if self.chat_enabled_var.get():
            self.chat_allowed.add(key)
        else:
            self.chat_allowed.discard(key)
            self.cloud_allowed.discard(key)
            self.cloud_opt_in.set(False)
            self.cancel()
        self.set_status("Анализ диалога разрешён" if self.chat_enabled_var.get()
                        else "Анализ диалога выключен")

    def toggle_cloud(self):
        if self.current is None or not self.chat_enabled_var.get():
            self.cloud_opt_in.set(False)
            return
        key = chat_key(self.current)
        if self.cloud_opt_in.get():
            self.cloud_allowed.add(key)
            self.set_status("Облако разрешено только для этого чата. Каждый запрос всё равно требует подтверждения.")
        else:
            self.cloud_allowed.discard(key)

    def render_messages(self):
        if not hasattr(self, "tree"):
            return
        for item in self.tree.get_children():
            self.tree.delete(item)
        chat = self.current
        if chat is None:
            return
        messages = field(chat, "messages", [])
        cache_version = import_fingerprint(chat) if self.store else None
        query = self.search_var.get().casefold().strip()
        candidate_ids = set(select_moments(messages)) if self.mode.get() == "Моменты" else set()
        shown = 0
        self._selected_cache = {}
        for msg in messages:
            msgid = field(msg, "id")
            author = str(field(msg, "author", ""))
            text = str(field(msg, "text", ""))
            rating = self.store.get(chat, msgid, import_hash=cache_version) if self.store else None
            if query and query not in text.casefold() and query not in author.casefold():
                continue
            if self.mode.get() == "Моменты" and not query and msgid not in candidate_ids and not rating:
                continue
            if shown >= 900:
                break
            self._selected_cache[str(msgid)] = msg
            symbol = CATEGORIES[rating["category"]][0] if rating else ("◌" if msgid in candidate_ids else "")
            tag = "label_" + rating["category"] if rating else ("suggest" if msgid in candidate_ids else "")
            snippet = " ".join(text.split())[:180]
            self.tree.insert("", "end", iid=str(msgid), values=(msgid, author[:40], snippet, symbol),
                             tags=(tag,) if tag else ())
            shown += 1
        self.display_notice.configure(text=(f"Показано {shown} из {len(messages)} сообщений."
                                            + (" ◌ — кандидаты, ещё НЕ оценки ИИ." if candidate_ids else "")
                                            + (" Ограничение отображения: 900 строк." if shown >= 900 else "")))
        if self.selected_id is not None and str(self.selected_id) in self.tree.get_children():
            self.tree.selection_set(str(self.selected_id))
        else:
            self.selected_id = None
            self.render_selected()

    def select_message(self, _=None):
        selection = self.tree.selection()
        if not selection:
            return
        self.selected_id = int(selection[0])
        self.render_selected()

    def render_selected(self):
        self.selected_text.configure(state="normal")
        self.selected_text.delete("1.0", "end")
        chat = self.current
        msg = next((m for m in field(chat, "messages", []) if field(m, "id") == self.selected_id), None)
        if msg is None:
            self.selected_caption.configure(text="Выбери реплику")
            self.selected_text.configure(state="disabled")
            self.rating_label.configure(text="—  Нет оценки", fg=MUTED)
            self.explanation.configure(text="Никакой результат не выдумывается.")
            self.evidence.configure(text="")
            return
        author = field(msg, "author", "")
        self.selected_caption.configure(text=f"#{self.selected_id} · {author}")
        self.selected_text.insert("1.0", field(msg, "text", ""))
        self.selected_text.configure(state="disabled")
        rating = self.store.get(chat, self.selected_id) if self.store else None
        if rating:
            symbol, label, color = CATEGORIES[rating["category"]]
            self.rating_label.configure(text=f"{symbol}   {label}", fg=color)
            self.explanation.configure(text=rating["explanation"] + "\n\nИсточник: " +
                                       ("вручную" if rating["source"] == "manual" else rating["model"]))
            self.evidence.configure(text="Контекст: " + ", ".join("#" + str(i) for i in rating["evidence_ids"]))
            self.manual_category.set(rating["category"])
        else:
            self.rating_label.configure(text="—  Нет оценки", fg=MUTED)
            self.explanation.configure(text="Категория не определена. Запусти локальную модель или назначь вручную.")
            self.evidence.configure(text="")

    def require_target(self):
        if self.current is None or self.selected_id is None:
            raise ReviewError("Сначала выбери сообщение в списке")
        if not self.chat_enabled_var.get():
            raise ReviewError("Сначала разреши анализ текущего диалога")
        if self.mode.get() == "Выключено":
            raise ReviewError("Сначала включи режим «Моменты» или «Все сообщения»")
        if self.busy:
            raise ReviewError("Другая операция уже выполняется")
        return self.current, self.selected_id

    def run_async(self, work, on_success, label):
        if self.busy:
            self.set_status("Предыдущая операция ещё выполняется", error=True)
            return
        self.busy = True
        self.cancel_event = threading.Event()
        self.cancel_button.configure(state="normal")
        self.set_status(label + "…")
        stop = self.cancel_event
        def go():
            try:
                result = work(stop)
                self.pending.put(("done", label, result, on_success))
            except Exception as exc:
                self.pending.put(("error", label, exc, on_success))
        threading.Thread(target=go, daemon=True).start()

    def poll_events(self):
        try:
            while True:
                kind, label, result, callback = self.pending.get_nowait()
                self.busy = False
                self.cancel_event = None
                self.cancel_button.configure(state="disabled")
                if kind == "error":
                    self.set_status(f"{label}: {str(result)[:350]}", error=True)
                    messagebox.showerror("БРИИИЛИАНТ", f"{label}\n\n{str(result)[:800]}", parent=self)
                else:
                    try:
                        callback(result)
                    except Exception as exc:
                        self.set_status("Ошибка отображения: " + str(exc)[:250], error=True)
        except queue.Empty:
            pass
        if self.winfo_exists():
            self.after(125, self.poll_events)

    def check_local(self):
        try:
            from local_engine import healthcheck
            address = self.endpoint.get().strip()
            self.run_async(lambda _: healthcheck(address),
                           lambda ok: self.set_status("Локальная модель доступна" if ok else
                                                      "Локальная модель не запущена; нажми «Запустить локальную модель»",
                                                      error=not ok), "Проверка локального ИИ")
        except Exception as exc:
            self.set_status(str(exc), error=True)

    def start_model(self):
        try:
            from model_launcher import start_local_model
            server = start_local_model(endpoint=self.endpoint.get().strip())
            self.set_status(server)
        except Exception as exc:
            messagebox.showerror("Локальная модель", str(exc)[:500], parent=self)

    def stop_model(self):
        try:
            from model_launcher import stop_local_model
            ended = stop_local_model()
            self.set_status("Локальная модель остановлена" if ended else
                            "В этом приложении нет запущенного локального сервера")
        except Exception as exc:
            self.set_status(str(exc)[:250], error=True)

    def analyze_local(self):
        try:
            chat, target = self.require_target()
            from local_engine import analyze_local
            from model_launcher import local_model_id
            messages = [message_dict(m) for m in field(chat, "messages", [])]
            endpoint = self.endpoint.get().strip()
            def work(stop):
                model_id = local_model_id(endpoint)
                return analyze_local(messages, target, endpoint=endpoint, model=model_id,
                                     cancel_event=stop)
            self.run_async(work, lambda rating: self.save_rating(chat, target, rating, "local", "Qwen3.5 · локально"),
                           "Локальный разбор выбранной реплики")
        except Exception as exc:
            self.set_status(str(exc), error=True)
            messagebox.showwarning("Локальный ИИ", str(exc)[:450], parent=self)

    def load_models(self):
        try:
            if self.busy:
                return
            import cloud_engine
            import siwc_windows as api
            self.run_async(lambda _: api.discover_models(), self.models_loaded,
                           "Список моделей ChatGPT (без генерации)")
        except Exception as exc:
            self.set_status(str(exc), error=True)

    def models_loaded(self, models):
        self.models = [item["slug"] for item in models]
        self.cloud_box.configure(values=self.models)
        if self.models:
            self.cloud_model.set(self.models[0])
        self.set_status(f"Подключение ChatGPT: {len(self.models)} доступных моделей. Генерация не запускалась.")

    def analyze_cloud(self):
        try:
            chat, target = self.require_target()
            if not self.cloud_opt_in.get():
                raise ReviewError("Сначала разреши облако для ЭТОГО диалога")
            if not self.cloud_model.get():
                raise ReviewError("Сначала нажми «Обновить модели ChatGPT»")
            import cloud_engine
            payload, context, fingerprint = cloud_engine.build_preview(field(chat, "messages", []), target)
            self.confirm_cloud_modal(chat, target, self.cloud_model.get(), payload, fingerprint)
        except Exception as exc:
            messagebox.showwarning("Согласие на облачный анализ", str(exc)[:450], parent=self)

    def confirm_cloud_modal(self, chat, target, model, payload, fingerprint):
        modal = tk.Toplevel(self)
        modal.title("Подтверждение отправки в OpenAI · один запрос")
        modal.geometry("710x700")
        modal.configure(bg=PANEL)
        modal.transient(self)
        modal.grab_set()
        tk.Label(modal, text="Передача фрагмента переписки в OpenAI", bg=PANEL, fg=FG,
                 font=("Segoe UI", 17, "bold"), padx=17, pady=14).pack(anchor="w")
        tk.Label(modal, text=(f"Модель: {model} · реплика #{target}. Ниже — ТОЧНОЕ содержание пользовательского "
                              "поля, которое будет отправлено. Инструкция модели отдельно добавляется по рубрике v4."),
                 bg=PANEL, fg=MUTED, justify="left", wraplength=660).pack(fill="x", padx=17, pady=(0, 10))
        preview = scrolledtext.ScrolledText(modal, bg=BG, fg=FG, font=("Consolas", 10), wrap="word",
                                            height=17, padx=12, pady=12)
        preview.pack(fill="both", expand=True, padx=15, pady=7)
        preview.insert("1.0", payload["input"][0]["content"])
        preview.configure(state="disabled")
        accept = tk.BooleanVar(value=False)
        credits = tk.BooleanVar(value=False)
        tk.Checkbutton(modal, text="Разрешаю передачу ЭТОГО фрагмента и один расходующий лимит Plus запрос",
                       variable=accept, bg=PANEL, fg=FG, selectcolor=PANEL_ALT,
                       activebackground=PANEL, activeforeground=FG, wraplength=640).pack(anchor="w", padx=17, pady=(10, 4))
        tk.Checkbutton(modal, text="Проверил ChatGPT → Settings → Usage: дополнительные платные credits выключены",
                       variable=credits, bg=PANEL, fg=FG, selectcolor=PANEL_ALT,
                       activebackground=PANEL, activeforeground=FG, wraplength=640).pack(anchor="w", padx=17, pady=(0, 9))
        tk.Label(modal, text="store:false · API может учитывать запрос в лимите Plus. Отмена не гарантирует возврат лимита.",
                 bg=PANEL, fg=MUTED, wraplength=640).pack(padx=17, anchor="w")
        bar = ttk.Frame(modal, style="Panel.TFrame")
        bar.pack(fill="x", padx=15, pady=16)
        ttk.Button(bar, text="Отмена", command=modal.destroy).pack(side="left")
        def submit():
            if not (accept.get() and credits.get()):
                messagebox.showwarning("Согласие", "Для этого запроса требуются оба подтверждения.", parent=modal)
                return
            if self.current is not chat or not self.cloud_opt_in.get():
                messagebox.showwarning("Диалог изменён", "Выбранный диалог уже изменился — отмена.", parent=modal)
                return
            modal.destroy()
            import cloud_engine
            def work(stop):
                return cloud_engine.cloud_review(field(chat, "messages", []), target, model,
                                                 preview_fingerprint=fingerprint,
                                                 explicit_user_consent=True, no_paid_credits_confirmed=True,
                                                 chat_enabled=(chat_key(chat) in self.cloud_allowed),
                                                 cancel_event=stop)
            self.run_async(work, lambda returned: self.cloud_finished(chat, target, returned, model),
                           "Облачный разбор выбранной реплики")
        ttk.Button(bar, text="Отправить один запрос", style="Primary.TButton", command=submit).pack(side="right")

    def cloud_finished(self, chat, target, returned, model):
        result, usage = returned
        self.save_rating(chat, target, result, "cloud", model)
        if isinstance(usage, dict):
            self.set_status("Ответ OpenAI получен, total_tokens: " +
                            str(usage.get("total_tokens", "не сообщено")) + " (НЕ остаток Plus)")

    def cancel(self):
        if self.cancel_event is not None and not self.cancel_event.is_set():
            self.cancel_event.set()
            self.set_status("Отмена запрошена; уже отправленный облачный запрос мог израсходовать Plus.")

    def save_rating(self, chat, target, result, source, model):
        if not self.store:
            raise ReviewError("Локальное хранилище недоступно; исходный файл кэша не изменён")
        self.store.put(chat, target, result, source=source, model=model)
        if chat is self.current:
            self.render_messages()
            if str(target) in self.tree.get_children():
                self.tree.selection_set(str(target))
                self.tree.see(str(target))
                self.selected_id = target
                self.render_selected()
        self.set_status("Оценка сохранена локально (DPAPI), без повторного хранения текста диалога.")

    def save_manual(self):
        try:
            chat, target = self.require_target()
            context = selected_context(field(chat, "messages", []), target)
            category = self.manual_category.get()
            explanation = self.manual_explain.get().strip()
            from app_core import validated_rating
            data = validated_rating({"target_message_id": target,
                                     "author": next(m["who"] for m in context if m["id"] == target),
                                     "category": category, "evidence_ids": [],
                                     "explanation": explanation}, context, target)
            self.save_rating(chat, target, data, "manual", "самостоятельно")
        except Exception as exc:
            messagebox.showwarning("Ручная оценка", str(exc)[:450], parent=self)

    def remove_rating(self):
        if not self.store or self.current is None or self.selected_id is None:
            return
        bucket = self.store.data["ratings"].get(chat_key(self.current), {})
        if str(self.selected_id) in bucket:
            bucket.pop(str(self.selected_id))
            self.store.save()
            self.render_messages()
            self.render_selected()
            self.set_status("Оценка удалена из локального кэша.")

    def export_chat(self):
        if self.current is None or not self.store:
            return
        if not messagebox.askyesno("Экспорт отчёта", "Экспорт содержит цитаты сообщений. Сохранить только выбранные оценки?", parent=self):
            return
        anonymize = messagebox.askyesno("Имена участников", "Заменить имена на «Участник 1» и т. д.?", parent=self)
        filename = filedialog.asksaveasfilename(parent=self, title="Экспорт разборов",
                                               defaultextension=".html",
                                               filetypes=[("HTML-отчёт", "*.html"), ("JSON", "*.json")])
        if not filename:
            return
        try:
            n = export_reviews(self.current, self.store, Path(filename), anonymize=anonymize)
            self.set_status(f"Сохранено {n} выбранных оценок в файл, без сети.")
        except Exception as exc:
            messagebox.showerror("Экспорт", str(exc)[:450], parent=self)

    def clear_ratings(self):
        if self.current is None or not self.store:
            return
        if messagebox.askyesno("Удаление", "Удалить ВСЕ сохранённые оценки этого диалога?\nИсходный экспорт не затрагивается.", parent=self):
            self.store.clear_chat(self.current)
            self.render_messages()
            self.render_selected()
            self.set_status("Локальные оценки текущего чата удалены.")

    def close(self):
        self.cancel()
        try:
            from model_launcher import stop_local_model
            stop_local_model()
        except Exception:
            pass
        self.destroy()


if __name__ == "__main__":
    BrilliantApp().mainloop()
