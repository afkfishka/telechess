"""Synthetic lifecycle test using the real bundled SDK, not a Telegram session.

Run with the Release embedded python.exe -B and the path to the release plugin.
Only the native extension is mocked; SDK trust and Python fallback sandbox stay on.
The explicit fixture trust operation is restricted to the temporary copy.
"""
import pathlib
import queue
import shutil
import sys
import tempfile
import time
import types


def main():
    source = pathlib.Path(sys.argv[1]).resolve(strict=True)
    assert source.name == "brilliant_telegram_windows.plugin"
    sys.path.insert(0, str(pathlib.Path(sys.executable).parent / "extera"))
    callbacks = queue.Queue()
    calls = []
    logs = []
    native = types.ModuleType("_extera")
    native.log = lambda value: logs.append(str(value))
    native.toast = lambda value: calls.append(("toast", str(value)))
    native.run_on_main = lambda callback, delay=0: callbacks.put(callback)
    native.settings_changed = lambda *args: None
    native.set_brilliant_badge = lambda *args: calls.append(("badge", args)) or True
    native.set_brilliant_chat_enabled = lambda *args: calls.append(("enabled", args)) or True
    native.clear_brilliant_badges = lambda *args: calls.append(("clear", args)) or True
    sys.modules["_extera"] = native
    import extera_host as host

    with tempfile.TemporaryDirectory(prefix="brilliant-sdk-fixture-") as temp:
        root = pathlib.Path(temp)
        plugins, settings = root / "plugins", root / "settings"
        plugins.mkdir()
        target = plugins / source.name
        shutil.copyfile(source, target)
        host._init({"plugins": str(plugins), "settings": str(settings),
                    "safe_mode": False, "unknown_sources": False,
                    "sandbox_prompts": False, "sandbox_level": 1, "lang": "en"})
        plugin_id = "brilliant_telegram_windows"
        record = host._records[plugin_id]
        assert record.instance is None and record.error == "UNKNOWN_SOURCE", record.error
        print("REAL_SDK_FIXTURE_UNKNOWN_SOURCE_PASS", flush=True)
        # Simulate the confirmed trust of the temporary fixture only.
        assert target.is_relative_to(root) and target != source
        assert host._trust({"path": str(target)})
        install = {"path": str(target), "shown": ["messages.read"], "granted": ["messages.read"]}
        host._install(install)
        record = host._records[plugin_id]
        assert record.instance is not None, record.error
        print("REAL_SDK_FIXTURE_LOAD_PASS", flush=True)
        items = host._settings_items(plugin_id)
        diagnostic = next(item for item in items if item.get("clickable")
                          and item.get("text") == "Самопроверка БРИИИЛИАНТА")
        print("REAL_SDK_SETTINGS_PASS", flush=True)
        if "--offline" in sys.argv[2:]:
            # Caller must verify that there is no listener on 127.0.0.1:8080.
            # Exercise the genuine settings dispatch with only fictional input.
            instance = record.instance
            action = {"id": plugin_id, "index": diagnostic["index"]}
            assert host._setting_click(action)
            assert instance._diagnostic is not None, "diagnostic did not start"
            started = instance._diagnostic
            assert host._setting_click(action)
            assert instance._diagnostic is started, "duplicate diagnostic"
            deadline = time.monotonic() + 8
            while instance._diagnostic is not None and time.monotonic() < deadline:
                try:
                    callbacks.get(timeout=0.1)()
                except queue.Empty:
                    pass
            assert instance._diagnostic is None, "diagnostic did not finish"
            assert instance._modes == {} and not any(name == "badge" for name, _ in calls)
            print("REAL_SDK_FIXTURE_OFFLINE_ACTION_PASS", flush=True)
        # Genuine SDK menu and event dispatch, deterministic fictional model
        # output. This tests adapter routing, not model quality or native Qt.
        instance = record.instance
        account, peer = "9007199254740997", "12345"
        scope = {"brilliant_account": account, "brilliant_dialog": peer}
        toggle = "brilliant.toggle_chat_mode"
        selected = "brilliant.review_selected_message"
        history = "brilliant.review_loaded_history"
        chat_menu = {item["id"] for item in host._menu_list({"type": "CHAT_ACTION_MENU"})}
        message_menu = {item["id"] for item in host._menu_list({"type": "MESSAGE_CONTEXT_MENU"})}
        assert {toggle, history} <= chat_menu and selected in message_menu

        def click(action, **extra):
            assert host._menu_click({"id": action, "context": {**scope, **extra}})

        def event(name, **update):
            host._event({"type": "update", "name": name, "account": 0,
                         "brilliant_account": account,
                         "update": {"dialog_id": peer, **update}})

        def drain_until(predicate):
            deadline = time.monotonic() + 5
            while not predicate() and time.monotonic() < deadline:
                try:
                    callbacks.get(timeout=0.05)()
                except queue.Empty:
                    pass
            assert predicate(), "timed out waiting for synthetic callback"

        def drain():
            while not callbacks.empty():
                callbacks.get_nowait()()

        inferred = []

        def fictional_model(messages, target, stop):
            inferred.append(target)
            row = next(item for item in messages if item["id"] == target)
            return {"target_message_id": target, "author": row["who"],
                    "category": "none" if target == 3 else "good",
                    "evidence_ids": [], "explanation": "Fictional test result"}

        instance._controller._local_infer = fictional_model
        instance._controller._cooldown = 0
        rows = [{"id": i, "dialog_id": peer, "author": "Fixture", "text": f"Fictional {i}"}
                for i in range(1, 4)]
        assert not host._menu_click({"id": toggle, "context": {"account": 0, "dialog_id": peer}})
        click(selected, message_id=1, messages=rows)
        event("brilliantNewMessage", id=100, author="Fixture", text="Fictional opt-out")
        assert not inferred and instance._controller.mode(account, peer) == "off"
        click(toggle)
        assert instance._controller.mode(account, peer) == "moments"
        click(toggle)
        assert instance._controller.mode(account, peer) == "all"
        click(selected, message_id=1, messages=rows)
        drain_until(lambda: any(name == "badge" and args[:4] == (int(account), int(peer), 1, "good")
                                for name, args in calls))
        click(history, messages=rows)
        drain_until(lambda: not instance._history_runs and {1, 2, 3} <= set(inferred))
        drain()
        assert instance._controller.get_badge(account, peer, 2) is not None
        assert instance._controller.get_badge(account, peer, 3) is None
        # Exercise the real adapter's 20/20/5 continuation, not a mocked
        # controller.review_history. The model alone is deterministic here.
        many = [{"id": i, "dialog_id": peer, "author": "Fixture", "text": f"Fictional {i}"}
                for i in range(101, 146)]
        click(history, messages=many)
        drain_until(lambda: not instance._history_runs and set(range(101, 146)) <= set(inferred))
        drain()
        assert all(instance._controller.get_badge(account, peer, i) is not None for i in range(101, 146))
        assert sum(101 <= i <= 145 for i in inferred) == 45
        print("REAL_SDK_FIXTURE_HISTORY_45_TARGETS_PASS", flush=True)
        event("brilliantNewMessage", id=4, author="Fixture", text="Fictional new message")
        drain_until(lambda: instance._controller.get_badge(account, peer, 4) is not None)
        event("brilliantMessageDeleted", id=4)
        assert instance._controller.get_badge(account, peer, 4) is None
        assert instance._controller.get_badge("other-account", peer, 1) is None
        host._set_enabled_core({"id": plugin_id, "enabled": False})
        drain()
        host._set_enabled_core({"id": plugin_id, "enabled": True})
        instance = host._records[plugin_id].instance
        assert instance._controller.mode(account, peer) == "all", "opt-in not restored"
        click(toggle)
        assert instance._controller.mode(account, peer) == "off"
        assert not instance._controller._badges
        print("REAL_SDK_FIXTURE_MENU_EVENT_IDENTITY_PERSISTENCE_PASS", flush=True)
        for _ in range(2):
            host._set_enabled_core({"id": plugin_id, "enabled": False})
            assert host._records[plugin_id].instance is None
            host._set_enabled_core({"id": plugin_id, "enabled": True})
            assert host._records[plugin_id].instance is not None, host._records[plugin_id].error
            host._install(install)
            assert host._records[plugin_id].instance is not None, host._records[plugin_id].error
        assert sum(name == "clear" for name, _ in calls) >= 4
        host._shutdown({})
        print("REAL_SDK_FIXTURE_RELOAD_UPDATE_UNLOAD_PASS", flush=True)


if __name__ == "__main__":
    main()
