# Native contract for canonical windows/brilliant_plugin.py

This contract describes the native patch required by the canonical Python source. It is not a second plugin implementation.

## Python entry points

BrilliantPlugin.on_plugin_load() calls _require_native_patch() before creating the controller. The following _extera methods must exist and be callable:

| Method | Expected arguments | Use |
|---|---|---|
| set_brilliant_badge | (account, peer, message_id, category, explanation) | Set or erase one badge for an exact Telegram message. Empty category erases. |
| set_brilliant_chat_enabled | (account, peer, enabled) | Enable/disable the native badge gate for one account/chat. |
| clear_brilliant_badges | () | Clear transient badge state when the plugin unloads. |
| toast | (text) | Show a generic local-model failure notice; never include message text or exception details. |

If any of the first three methods is missing, _require_native_patch() raises and plugin load stops. This is fail-closed. The plugin does not fall back to a floating window, fake message text, or a cloud provider.

_native_call() suppresses runtime bridge exceptions. Therefore callable methods are only an ABI-presence check, not proof that the renderer actually updates. The compiled host still needs a smoke test for enable, badge set/erase, repaint and unload.

## Native events

The canonical adapter accepts exactly these custom event names:

- brilliantSeedContext — after explicit chat opt-in, up to 30 already-rendered messages;
- brilliantNewMessage — a new message for an opted-in account/chat;
- brilliantMessageEdited — updates the cached message after an edit in an opted-in chat;
- brilliantMessageDeleted — invalidates a deleted message's badge.

The callback ignores the generic SDK event updateNewMessage before inspecting its payload. The native producer must gate brilliantNewMessage and brilliantSeedContext by exact (stable session ID, typed peer ID) before constructing their full message payloads. Brilliant-specific identifiers larger than 2^53 must travel as decimal JSON strings, never floating-point numbers; the Python adapter rejects float-valued identifiers.

The upstream data_session.cpp currently calls NotifyNewMessage() only when NewMessageType::Unread. Automatic Brilliant analysis therefore covers unread new messages only; outgoing/already-read message arrival is not included by this hook. Confirm this is the intended product scope or add a separate native event path.

The generic exDesktop NotifyNewMessage API is a separate host-wide event. If the native host continues to serialize and dispatch full MessageToJson payloads for all chats to every plugin callback, this Python adapter's early return does not prevent other installed plugins from receiving those generic payloads. Treat that as a host privacy boundary to verify in the native patch; do not claim that Python-side filtering changes generic SDK delivery.

## Menu context

Chat menu context must include Brilliant-only identity fields, which the patched SDK forwards to Python as `account` and `dialog_id`:

- `brilliant_account`: exact `session.uniqueId()` as a decimal string, not the SDK's selected-account index;
- `brilliant_dialog`: exact typed `PeerId.value` as a decimal string, not a bare dialog ID converted to a JSON double.

Chat menu item ID `brilliant.review_loaded_history` additionally receives `messages`: chronological rows from the clicked chat's **already loaded** `History::blocks` when that account/chat is opted in. The native producer checks the exact account, peer and session before reading the loaded messages. The Python handler verifies opt-in before accessing the rows, rejects cross-chat rows, and accepts at most 5,000 valid loaded messages. It schedules targets in batches of 20 (within the controller's 40-target limit), stops on opt-out/edit/delete/unload or failed local inference, and never fetches older messages.

Message menu item ID is brilliant.review_selected_message. Its context must include:

- account, dialog_id, message_id;
- messages: at most 36 already-loaded rows, ordered oldest to newest, containing up to 30 previous messages, the selected message, and up to 5 following messages.

Each row should contain id, typed dialog_id as a decimal string, sender_id or author, text, date, and service. The Python _message_from_native() rejects an explicit dialog_id that differs from the selected peer; the native layer should still provide a same-peer snapshot.

The selected-message action reviews only its one target against this bounded in-memory snapshot. The separate loaded-history chat action reviews all eligible targets from the native snapshot (up to 5,000) only after the user clicks it. Neither action calls Telegram history APIs, paginates, reads Telegram storage, or backfills over the network.

## Badge identity and rendering

The registry key is exactly (stable session ID, typed peer ID, message ID). Never use an account index, bare dialog ID, visible order, display name, or message text as an identity. Python mode settings live under `chat_modes_v2`; old `chat_modes` account-index keys are ignored and never migrated.

The Python controller can call set_brilliant_badge from its inference worker thread. The C++ bridge must marshal registry mutation and HistoryView invalidation to the Qt UI thread. It must not touch Qt widgets from the Python worker.

The renderer must draw only in the reserved free margin next to the bubble. If there is not enough room, draw nothing rather than overlaying message text. Tooltip text must be HTML-escaped before being returned to Telegram's tooltip path.

## Local model boundary

The installable single-file package embeds exactly three generated runtime files: telegram-integration/shared/brilliant_embedded_controller.py (built from shared/controller.py), product/brilliant_local_engine.py (built from product/local_engine.py) and product/brilliant_app_core.py (built from product/app_core.py). On load, it writes them into its own file_utils.get_plugin_dir(__id__)/runtime directory. That folder is the supported plugin-owned data path and does not require the files permission. The canonical source is a template with `_RUNTIME_SOURCE = {}`; the deterministic release replaces that placeholder with the generated source dictionary, so source and dist intentionally differ.

The canonical plugin imports brilliant_embedded_controller.local_backend("http://127.0.0.1:8080"). The bundled local engine accepts only HTTP loopback IP literals. The plugin must never add a remote endpoint or cloud fallback. The local model launcher is a separate user-started PowerShell process; the plugin runtime bundle does not include or import product/model_launcher.py.

The plugin does not start llama-server.exe. The user can explicitly start the existing local model launcher or the trusted Windows integration launcher outside the plugin sandbox. If the server is absent, inference fails and the plugin shows a generic error.

## Loading and trust in SDK 1.4.6.5

On Windows, `exd_plugins.cpp::DataPath()` uses `<workdir>/tdata/plugins/`. `extera_host.load_all()` discovers only `.plugin`/`.elyx` files in this directory; `file_utils.get_plugin_dir()` resolves `<workdir>/tdata/plugins/.data/<plugin_id>`. `core/launcher.cpp` accepts `-workdir <directory>` as a separate-profile argument. The SDK's `extera_host._blocked_reason()` returns `UNKNOWN_SOURCE` when a manually copied file is not trusted and `plugins_unknown_sources` is false (the default). Copying the file alone is insufficient to activate it. Trust and `messages.read` must be explicitly confirmed by the user in the exDesktop plugin manager; launcher scripts must not add hashes to `_trusted.json` or enable unknown sources automatically.

## Verified SDK source

Pinned exDesktop source commit: 448b689412e49a9d5eeec00c35c2723956aeb5db.

- Telegram/SourceFiles/exd/python/base_plugin.py — on_update_hook, add_menu_item, get_setting, set_setting.
- Telegram/SourceFiles/exd/python/extera_host.py — dispatch and menu context.
- Telegram/SourceFiles/exd/python/exd_sandbox.py — deny_path, check_net, process gates and environment sanitization.
- Telegram/SourceFiles/exd/python/metadata_parser.py — messages.read and files are valid permissions.
- docs/sdk/desktop-sdk.md — .plugin single-file format and sandbox behavior.
