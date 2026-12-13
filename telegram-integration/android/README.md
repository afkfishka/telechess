# БРИИИЛИАНТ — Android Telegram plugin

**Plugin source, not a standalone APK.** This is a separate integration zone; the finished identity APK and its sources are not extended or modified.

## Exact compatibility target

- exteraless stable **13.3.1**
- bundled exteraGram Python plugin SDK **1.4.6.5**
- CPython 3.11 plugin runtime
- Metadata is pinned with exact version gates: app ==13.3.1, SDK ==1.4.6.5. Do not loosen these gates for another release until ChatMessageCell and its draw geometry are re-audited.

The source-verified reference PoC is ../product/telegram_plugin/android_exteraless.plugin (read-only; not modified). Its companion research notes are in ../product/telegram_plugin/README.md.

## Implemented

1. **Actual bubble renderer:** uses SDK get_method + hook_method on org.telegram.ui.Cells.ChatMessageCell.onDraw(android.graphics.Canvas). The hook reads the exact source-verified API surface: cell.getMessageObject(), cell.currentAccount, message.getDialogId(), message.getId(), message.isOutOwner(), and cell.currentBackgroundDrawable.getBounds(). It paints a 16dp glyph beside the bubble's lower corner only if there is free margin; otherwise it skips the glyph rather than covering text.
2. **Safe hook lifecycle:** renderer is globally off by default. It is installed only after the user enables bubble badges and at least one valid manual annotation exists. It is explicitly unhooked on unload or when disabled/empty.
3. **Message update receiver:** registers TL_updateNewMessage and TL_updateEditMessage. Only account/chat pairs explicitly enabled by the user are accepted. IDs are read first; message text is read only after the chat opt-in. An edited message invalidates its previous annotation.
4. **Account/chat isolation:** chat opt-ins and annotations use account_id + dialog_id (+ message_id), avoiding collisions across Telegram accounts.
5. **Per-chat settings:** Chat Action menu offers local processing enable/disable. Every new chat defaults to off.
6. **Manual annotation:** message context menu opens a category selector and a user-written explanation input. A second menu item opens the stored explanation. Only source=manual annotations are ever rendered.
7. **Manual history action:** Chat Action menu offers “Разобрать загруженную историю”. It snapshots at most 100 already-loaded visible message cells on the Android UI thread. It does not request older history or access the Telegram database. A bounded worker queue handles local triage.
8. **Offline triage:** a tiny local candidate filter schedules potentially relevant messages; it is not an evaluator and never assigns a category.

## Hard limitations

- **No Android GGUF/llama.cpp provider is packaged in this plugin.** Consequently autonomous chess ratings are not yet available. Candidate state is explicitly awaiting_local_model / not_selected with category null. The history action reports this limitation. No fake automatic badges.
- The research workspace does contain an ARM64 llama.cpp runtime and a Gemma 4 E2B GGUF (about 3.46 GB); they were inspected read-only and deliberately not copied, modified, or bundled into the plugin. A production integration needs a separately installed/selected model and a reviewed native-runtime bridge; the plugin's current permission set does not include native execution.
- The visible-history action covers only currently loaded cells (max 100), not the full chat archive.
- Java method hooks are powerful and version-fragile. exteraless classifies hooks as a dangerous permission with broad Java-hook access. Review all source before granting it.
- Static tests do not prove the plugin loads or draws in a real client. ADB was disconnected; no exteraless/Telegram package was installed, modified, or launched.

## Permissions and data flow

Declared capabilities: hooks, messages.read, settings. No network, message sending, file, native, or intent permission. No HTTP client, Telegram request, send/edit/delete API, access token, refresh token, or identity-app credential is used. Text is accessed only after per-chat opt-in and kept in a bounded in-memory worker queue; only identifiers/category/explanation/state are persisted in plugin settings. The plugin does not change or send Telegram messages.

## Static tests

Run from this directory:

    python -m unittest discover -s tests -v
    python -c "import ast,pathlib; ast.parse(pathlib.Path('brilliant_conversation.plugin').read_text(encoding='utf-8'))"

The test suite checks exact version gates, source-verified drawing fields, bubble-margin collision checks, explicit render gate, account scoping, update receiver, UI-thread history snapshot, manual-only labels, unhook lifecycle, and absence of network/token/send surfaces.

## Manual installation (no automated package changes)

1. Install exteraless stable 13.3.1 with plugin support. Other versions are not supported by this pinned source.
2. In exteraless plugin settings, import brilliant_conversation.plugin. Review requested permissions: hooks, messages.read, settings. The hooks permission is broad and dangerous; do not grant it unless you reviewed the complete source.
3. Enable the plugin.
4. In plugin settings, enable “Включить значки в пузырях” (default off).
5. Open a chat → Chat Action menu → enable local processing for that account/chat (default off).
6. Long-press a message → “БРИИИЛИАНТ: оценить сообщение вручную”; select a category and add an explanation.
7. The glyph is drawn beside the bubble only if the real hook installed and the exact message identity resolves. “Почему эта оценка?” shows the user-written explanation.
8. Chat Action menu → “БРИИИЛИАНТ: разобрать загруженную историю (до 100)” queues at most 100 visible messages. With the current model-less backend, no chess categories will be produced.
9. Disable per-chat processing or the global renderer in settings. Disable/uninstall the plugin through the host plugin manager when finished.

**Do not install in official Telegram.** This package is for the pinned modded client only. It never copies Telegram session files or tokens.
