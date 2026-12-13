"""Small research-only Windows login window for real user-initiated SIWC consent.

The UI never receives or displays credentials. OAuth/network runs in a worker,
and results are posted back to the main Tk thread via queue.
"""
import contextlib
import ctypes
import io
import json
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox

import siwc_windows as api


class Window(tk.Tk):
    def __init__(self):
        self._single_instance = api.process_lock(api.GUI_LOCK, timeout=0.1)
        self._single_instance.__enter__()
        super().__init__()
        self.title("БРИИИЛИАНТ · подключение ChatGPT")
        self.geometry("970x620")
        self.minsize(830, 520)
        self.events = queue.Queue()
        self.busy = False
        self.models = []
        self.cancel_event = None
        self.create_widgets()
        self.refresh_status()
        if "разрешено использование лимитов" in self.state.get():
            self.append("ChatGPT подключён. «Доступные модели» проверяет соединение без запроса к модели и без расхода лимита.")
        else:
            self.append("Для облачной проверки сначала подключи аккаунт через «Войти через ChatGPT».")
        self.after(125, self.drain_events)

    def create_widgets(self):
        container = ttk.Frame(self, padding=23)
        container.pack(fill="both", expand=True)
        ttk.Label(container, text="БРИИИЛИАНТ", font=("Segoe UI", 22, "bold")).pack(anchor="w")
        ttk.Label(container, text="Исследовательское подключение ChatGPT • локальный Windows-клиент",
                  font=("Segoe UI", 10)).pack(anchor="w", pady=(1, 15))
        self.state = tk.StringVar(value="Не подключено")
        ttk.Label(container, textvariable=self.state, font=("Segoe UI", 11)).pack(anchor="w", pady=(0, 10))
        controls = ttk.Frame(container)
        controls.pack(fill="x", pady=(0, 12))
        self.login_button = ttk.Button(controls, text="Войти через ChatGPT",
                                       command=lambda: self.run(api.login, "Вход через браузер"))
        self.login_button.pack(side="left", padx=(0, 8))
        self.models_button = ttk.Button(controls, text="Доступные модели",
                                        command=lambda: self.run(api.discover_models, "Список моделей"))
        self.models_button.pack(side="left", padx=(0, 8))
        ttk.Button(controls, text="Управление лимитами", command=lambda: api.webbrowser.open(
            "https://chatgpt.com/settings/usage")).pack(side="left", padx=(0, 8))
        self.logout_button = ttk.Button(controls, text="Выйти",
                                        command=self.confirm_logout)
        self.logout_button.pack(side="left")
        self.statistics_button = ttk.Button(
            controls, text="Локальный учёт", command=lambda: self.run(api.local_statistics, "Локальный учёт")
        )
        self.statistics_button.pack(side="left", padx=(8, 0))
        ttk.Label(container, text="Облачная проверка только на вымышленном сценарии (не Telegram)",
                  font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(8, 6))
        choice = ttk.Frame(container)
        choice.pack(fill="x")
        ttk.Label(choice, text="Модель").pack(side="left", padx=(0, 7))
        self.model = tk.StringVar()
        self.model_box = ttk.Combobox(choice, textvariable=self.model, state="readonly", width=43)
        self.model_box.pack(side="left", padx=(0, 11), fill="x", expand=True)
        ttk.Label(choice, text="ID").pack(side="left", padx=(0, 7))
        self.case = tk.StringVar()
        ids = [row["id"] for row in json.loads(api.SOURCE.read_text(encoding="utf-8"))]
        self.case_box = ttk.Combobox(choice, textvariable=self.case, values=ids, state="readonly", width=27)
        self.case_box.pack(side="left")
        if ids:
            self.case.set(ids[0])
        self.consent = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            container, variable=self.consent,
            text="Разрешаю отправить ОДИН вымышленный эпизод на OpenAI и израсходовать лимит Plus"
        ).pack(anchor="w", pady=(12, 6))
        self.no_paid_credits = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            container, variable=self.no_paid_credits,
            text="Проверил в ChatGPT → Usage: расход дополнительных платных credits для приложения ВЫКЛЮЧЕН"
        ).pack(anchor="w", pady=(0, 6))
        self.analyze_button = ttk.Button(container, text="Проверить анализ (1 облачный запрос)",
                                          command=self.start_analysis)
        self.analyze_button.pack(anchor="w")
        self.cancel_button = ttk.Button(container, text="Отменить запрос", command=self.cancel_running,
                                        state="disabled")
        self.cancel_button.pack(anchor="w", pady=(5, 0))
        ttk.Label(container, text="Ни одна личная переписка не считывается. Без согласия запрос невозможен.",
                  wraplength=680, foreground="#555").pack(anchor="w", pady=(9, 8))
        self.log = tk.Text(container, height=10, wrap="word")
        self.log.pack(fill="both", expand=True)
        self.log.configure(state="disabled")

    def append(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def refresh_status(self):
        try:
            saved = api.read_session()
        except Exception:
            self.state.set("Ошибка доступа к зашифрованному хранилищу Windows")
            return
        if not saved or not saved.get("access_token"):
            self.state.set("ChatGPT: нет активной авторизации")
        elif saved.get("refresh_pending"):
            self.state.set("ChatGPT: обновление прервано, требуется повторный вход")
        elif saved.get("expires_at", 0) < time.time():
            self.state.set("ChatGPT: токен истёк, при запросе потребуется обновление")
        else:
            permission = api.NEEDED_SCOPE <= set(saved.get("scopes", []))
            self.state.set("ChatGPT: " + (saved.get("email") or "подключён аккаунт") +
                           (" • разрешено использование лимитов" if permission else " • лимиты НЕ разрешены"))

    def run(self, fn, label):
        if self.busy:
            self.append("Дождитесь окончания текущей операции.")
            return
        self.busy = True
        self.append(label + "…")
        self.set_active(False)
        if label == "Анализ":
            self.cancel_button.configure(state="normal")
        def worker():
            try:
                output = io.StringIO()
                # pythonw has no stdout; collect non-secret, human-readable
                # status lines for the GUI rather than losing/errors on print.
                with contextlib.redirect_stdout(output):
                    result = fn()
                self.events.put(("ok", label, (result, output.getvalue())))
            except Exception as exc:
                self.events.put(("error", label, str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def set_active(self, enabled):
        state = "normal" if enabled else "disabled"
        self.login_button.configure(state=state)
        self.models_button.configure(state=state)
        self.logout_button.configure(state=state)
        self.analyze_button.configure(state=state)
        self.statistics_button.configure(state=state)

    def cancel_running(self):
        if self.cancel_event is not None and not self.cancel_event.is_set():
            self.cancel_event.set()
            self.cancel_button.configure(state="disabled")
            self.append(
                "Сигнал отмены отправлен. Уже начатый запрос может списать лимит Plus; "
                "фактический результат проверь в локальном учёте и ChatGPT → Usage."
            )

    def drain_events(self):
        try:
            while True:
                kind, label, result = self.events.get_nowait()
                self.busy = False
                self.set_active(True)
                self.cancel_button.configure(state="disabled")
                self.refresh_status()
                if kind == "error":
                    self.append(label + ": ошибка — " + result)
                else:
                    value, printed = result
                    if label == "Список моделей":
                        self.models = value
                        self.model_box.configure(values=[m["slug"] for m in value])
                        self.model.set(value[0]["slug"] if value else "")
                        self.append("Доступных моделей: " + str(len(value)))
                    else:
                        self.append(label + ": завершено.")
                    if printed:
                        self.append(printed.strip())
                if label == "Анализ":
                    self.cancel_event = None
        except queue.Empty:
            pass
        self.after(125, self.drain_events)

    def start_analysis(self):
        if not self.consent.get():
            messagebox.showwarning("Согласие", "Подтверди одноразовую отправку вымышленного эпизода.")
            return
        if not self.no_paid_credits.get():
            messagebox.showwarning(
                "Платные credits",
                "Сначала отключи расход дополнительных credits в ChatGPT → Usage и подтверди это галочкой."
            )
            return
        if not self.model.get():
            messagebox.showinfo("Модель", "Сначала нажми «Доступные модели» и выбери одну.")
            return
        if not messagebox.askyesno("Отправка в OpenAI",
                                  "Отправить один ВЫМЫШЛЕННЫЙ эпизод и потратить лимит ChatGPT?"):
            return
        case, model = self.case.get(), self.model.get()
        self.consent.set(False)
        self.no_paid_credits.set(False)
        self.cancel_event = threading.Event()
        ev = self.cancel_event
        self.run(lambda: api.analyse(case, model, confirm=True, no_paid_credits=True,
                                     cancel_event=ev), "Анализ")

    def confirm_logout(self):
        if messagebox.askyesno("Выйти", "Отключить токен ChatGPT от этого компьютера?"):
            self.run(api.logout, "Выход")

    def destroy(self):
        try:
            super().destroy()
        finally:
            self._single_instance.__exit__(None, None, None)


if __name__ == "__main__":
    try:
        Window().mainloop()
    except api.SIWCError as exc:
        ctypes.windll.user32.MessageBoxW(
            None, str(exc), "БРИИИЛИАНТ — окно уже запущено", 0x40
        )
