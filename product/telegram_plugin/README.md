# БРИИИЛИАНТ — Telegram message-badge feasibility / PoC

**Research snapshot:** 2026-12-11  
**Scope:** Windows exDesktop and Android exteraless. Upstream repositories and documentation were inspected read-only. No Telegram client was installed, no Telegram account was authorised, and no real chat was opened or used.

## Executive verdict

| Target | Can a plugin draw a badge beside the actual message bubble? | Result |
|---|---|---|
| Windows — exDesktop | **No, not through its current plugin API.** | No fake UI or menu substitute was created. |
| Android — exteraless | **Technically yes, through a low-level Java/Xposed method hook.** There is no stable high-level bubble-render callback. | Experimental, version-pinned adapter: [android_exteraless.plugin](./android_exteraless.plugin). |

This is not a Telegram Bot API or TDLib feature. The Android route depends on the client fork's plugin engine and Telegram's internal ChatMessageCell implementation.

## Windows: exDesktop — not feasible through plugin SDK

Versions checked:

- Latest stable release on the research date: **exDesktop 7.5.1.2**, tag commit 448b689, released 2026-12-08.
- Telegram Desktop base: **7.5.1** (introduced in exDesktop 7.5.1.1).
- Plugin SDK bundled in the exact v7.5.1.2 tag: **exteraGram SDK 1.4.6.5** (_sdk_version.py).

The upstream SDK documentation is unusually explicit: on Android a plugin can hook Telegram Java methods, but exDesktop has no Java classes from the Android client. On PC only the enumerated emulated hooks work; Android interface hooks such as message cells and drawing are unavailable. The supported menu hooks (message context menu, chat menu, header plugin actions, etc.) are not a per-message paint callback and cannot satisfy the concept's requirement to show a 16–20 px icon next to each bubble.

The exDesktop release notes list message-menu, reaction, notification, chat-header, chat-list, player and profile-row hooks, then later add forwarding, pinning, send-menu, input-field, search and media-viewer hooks. None is a per-bubble renderer. **A context-menu item, notification, floating window or separate panel would be a different feature, not the requested badge; none is used as a fallback here.**

Conclusion: do not target exDesktop for inline message badges until its SDK exposes a documented message-cell/bubble render hook or an equivalent supported paint/view extension point.

## Android: exteraless — real but fragile PoC path

Versions checked:

- Latest stable release: **exteraless 13.3.1**, tag commit 996db78, released 2026-11-29.
- Plugin compatibility explicitly listed by that release: **exteraGram SDK 1.4.6.5**.
- The 2026-12-06 CI builds are pre-releases; one updates the Telegram base to **13.4.3**. This PoC deliberately does not claim compatibility with that moving pre-release branch.

The SDK documents MethodHook / hook_method(...) and reflection helpers. The pinned exteraless v13.3.1 source confirms the concrete render surface used by the adapter:

- org.telegram.ui.Cells.ChatMessageCell is the actual message cell.
- It declares protected onDraw(android.graphics.Canvas).
- It exposes getMessageObject() and currentAccount.
- The message object exposes getDialogId(), getId() and isOutOwner().
- currentBackgroundDrawable.getBounds() gives the current bubble bounds.

The PoC hooks ChatMessageCell.onDraw(Canvas) **after** the original draw and paints a small 16dp glyph in the free horizontal margin beside the bubble's lower corner. If there is not enough margin, it skips the badge rather than painting over message text. This is actual drawing into the message cell's Canvas, not a simulated context-menu entry or a separate floating window.

### Important stability limitation

This is a low-level hook against an internal Telegram class and method, not a promised stable bubble-plugin API. ChatMessageCell, onDraw, the message getter, drawable bounds and layout geometry can change between client versions. The adapter therefore pins **exactly exteraless 13.3.1 / SDK 1.4.6.5** and must be re-audited against source before any upgrade. The side-margin placement is provisional; RTL, grouped messages, media, avatars, selection overlays and high-DPI layouts have not been checked on a device. The Python callback runs on every hooked cell redraw; the empty-map gate avoids installing it when unused, but CPU/battery impact has not been benchmarked. A production renderer should move the hot drawing path into Java or a host-owned view layer. It has not been installed or run on a device in this task; no successful live rendering is claimed.

### What the adapter reads and draws

The hook reads only the visible cell's:

- account index (currentAccount);
- dialog ID (MessageObject.getDialogId());
- message ID (MessageObject.getId());
- incoming/outgoing direction (isOutOwner());
- current bubble drawable bounds.

It does **not** read message text, author name, reply text, media, timestamps, read state, history, contacts or profile information. It does not analyse chats and does not create labels. It only renders labels supplied manually in the plugin's own settings.

### Safe opt-in / zero data forwarding

The adapter has two independent local gates:

1. render_enabled defaults to **false**.
2. annotations_json defaults to an empty {} map.

No method hook is installed unless the user has manually enabled the renderer **and** supplied at least one valid annotation. Turning the switch off or clearing the map removes the hook. The plugin can be loaded without enabling rendering.

The host plugin-enabled state, the permission grant and the renderer switch are separate controls. exteraless may load a plugin after the host-level install/enable flow, but this code still installs no drawing hook until the internal switch is true and the map is non-empty.

The only declared permission is hooks. **exteraless explicitly treats this as a dangerous permission with broad Java-hooking control**; its permission model cannot confine a plugin to the few fields this PoC reads. The app removes hooks from effective permissions without the required consent/trust level. Review the complete source before granting it. The adapter declares no network, messages.send, files, settings, intents or native permission; it imports no network/client request helpers and has no send/edit/delete code. Annotation settings stay in the local plugin settings store. There is no telemetry, upload, external endpoint, cloud sync or background worker in this PoC.

This means zero forwarding by this adapter, not a claim that the host app or other plugins have zero network traffic.

### Local annotation format

Paste a JSON object in the plugin settings. Keys are account_id:dialog_id:message_id; values are one of the ten category names. Example below uses deliberately impossible/synthetic identifiers and does not refer to a real chat:

~~~json
{
  "2147483647:9223372036854775807:2147483647": "brilliant"
}
~~~

Supported categories and original glyphs:

| Category | Glyph |
|---|---|
| brilliant | !! |
| great | ! |
| best | ★ |
| excellent | ✓ |
| good | · |
| book | B |
| inaccuracy | ?! |
| mistake | ? |
| miss | × |
| blunder | ?? |

none is intentionally omitted. These are temporary text glyphs, not Chess.com artwork or a claim of visual parity with the concept's final icon set. Tap-to-explain, category tooltips, layout reservation and core-engine integration are not implemented in this PoC.

## Next implementation stages: observation and history

The current adapter is a renderer only. It does not watch messages and does not request history.

For the product flow (autonomous observation of new messages, manual analysis of old history), keep the two paths separate:

1. **New messages:** a separate opt-in observer can subscribe to exteraless' documented update hook for TL_updateNewMessage. The exteraless permission model marks update hooks as messages.read. The callback also identifies the account that produced the update, which may be a background account, so an implementation must enforce an explicit per-account/per-chat allowlist and a user-visible master switch. Do not run a historical backfill from this callback.
2. **Old history:** provide a deliberate user action (for example, an explicit chat action) and ask the user to select a bounded range. The future history reader must request the messages.read permission and read only that selected range after the action; no automatic history scan, chat-list sweep or background catch-up. This history path is not implemented or validated by the present PoC.
3. **Processing and storage:** keep raw message context and model inference on the same device. Persist only the minimum required local annotations and identifiers. No cloud model, remote endpoint, analytics or telemetry. If a separate local engine is used, design and review the local IPC boundary separately; never silently send chat text to a PC or a server.

## Windows follow-up: native Qt patch plan

The Python plugin SDK is not enough for inline drawing. The feasible Windows route is a separately maintained **native exDesktop fork/patch**, not a Python plugin workaround. No native source was modified in this task.

Pinned starting point: exDesktop 7.5.1.2 / Telegram Desktop 7.5.1. Source inspection identified:

- The message-specific paint override is HistoryView::Message::draw(Painter&, const PaintContext&) in Telegram/SourceFiles/history/view/history_view_message.cpp (around line 1841); the Message class is declared in history_view_message.h.
- The draw method already has the message item (data()), its FullMsgId and the message geometry. It calls drawBubble() and draws the message contents in the same pass, making this the correct native rendering layer.
- History::addNewMessage(...) is present in Telegram/SourceFiles/history/history.cpp (around line 676) as a candidate message-ingress point. Before using it for observation, trace its callers and distinguish live updates from history-page insertion so that opening old history does not silently trigger automatic analysis.

Concrete patch sequence:

1. Add a native MessageBadgeStore keyed by account/session identity plus HistoryItem::fullId(). Keep category, short explanation reference and state local; do not key by message text or sender name.
2. Add a MessageBadgeProvider interface to the exDesktop fork. Prefer an in-process local engine integration. If a separate local process is unavoidable, use a current-user-only Windows named pipe; do not use HTTP, public sockets or remote endpoints.
3. In HistoryView::Message::draw, after the bubble/content geometry is known, draw a 16–20 px icon in a reserved free margin. Respect incoming/outgoing alignment, media/grouped messages, selection, clipping, RTL, high-DPI and animation transforms. If there is no safe space, omit the icon rather than covering text or moving the bubble unexpectedly.
4. Add hit-testing in the message element's pointState/textState path so tapping the icon opens the locally stored explanation. Add an accessibility label. Keep the badge store and renderer independent from the message composer and sending path.
5. Add a user-controlled live-observation switch (default off) and per-chat allowlist. Attach to the live update dispatch path only after the update has been accepted; do not confuse History::addNewMessage calls used for history hydration with new live messages.
6. Add a separate manual history-analysis action with explicit chat/range selection. It must not be invoked by the live observer and must not scan all chats.
7. Rebase and re-audit the patch on every exDesktop update. This is a source fork, so it requires a build/release maintenance path; the Python plugin catalog cannot ship the native paint change.

The first native milestone should be a synthetic fixture-only renderer test (incoming/outgoing, narrow/wide text, photo/video, grouped messages, selection, RTL and high-DPI) before any account is connected.

## What was and was not tested

Completed read-only checks:

- Resolved exact upstream release tags and commits with git ls-remote and shallow read-only source checkouts in the OS temporary directory.
- Verified the exact exDesktop release-tag SDK version and the desktop SDK's explicit statement that Android message-cell/drawing hooks are unavailable on PC.
- Verified the exact exteraless stable-tag class, method, getters, account field and bubble drawable field used by the Android adapter.
- Verified exteraless' permission names and that hooks is explicitly classed as dangerous/full Java-hook control.
- Passed Python syntax/metadata checks and seven pure-data parser cases.
- Passed four synthetic stub-runtime checks: default-off state, installing the draw path only after both gates open, drawing to a fake Canvas for a matching synthetic ID, and removing the hook when the annotation map is cleared. These stubs do not emulate Telegram's real Android view system.
- Inspected exDesktop's native HistoryView::Message::draw paint path and History::addNewMessage ingress candidate to ground the Windows fork plan.

Not performed by design:

- no third-party Telegram client installation or update;
- no Telegram login, account/session/token access or authorisation;
- no opening, reading, exporting or sending real chats;
- no device test or live chat render test;
- no modification of existing app/core/benchmark files.

## Upstream sources

1. [exDesktop releases](https://github.com/metawka/exDesktop/releases) — current stable version and release notes; [tag v7.5.1.2](https://github.com/metawka/exDesktop/tree/v7.5.1.2).
2. [exDesktop SDK documentation at v7.5.1.2](https://github.com/metawka/exDesktop/blob/v7.5.1.2/Telegram/SourceFiles/exd/python/exd_desktop_sdk.md) — Android Java hooks versus desktop emulation and explicit absence of message-cell/draw hooks on PC.
3. [exDesktop _sdk_version.py at v7.5.1.2](https://github.com/metawka/exDesktop/blob/v7.5.1.2/Telegram/SourceFiles/exd/python/_sdk_version.py) — SDK 1.4.6.5.
4. [exteraless releases](https://github.com/exteraless/exteraless/releases) — stable 13.3.1 and later CI pre-releases; [tag v13.3.1](https://github.com/exteraless/exteraless/tree/v13.3.1).
5. [exteraless ChatMessageCell.java at v13.3.1](https://github.com/exteraless/exteraless/blob/v13.3.1/TMessagesProj/src/main/java/org/telegram/ui/Cells/ChatMessageCell.java) — actual cell draw method and bubble/message fields.
6. [exteraGram SDK: Xposed Method Hooking](https://plugins.exteragram.app/docs/xposed-hooking) — MethodHook, hook_method, reflection and unhooking API inherited by compatible plugins.
7. [exteraGram SDK: Common Telegram Classes](https://plugins.exteragram.app/docs/common-source-classes) — ChatMessageCell is the message-rendering class.
8. [exteraGram SDK: Plugin Settings](https://plugins.exteragram.app/docs/plugin-settings) — persisted Switch / EditText settings used for the opt-in gates.
9. [exteraGram SDK: Plugin Class / Update Hooks](https://plugins.exteragram.app/docs/plugin-class) — TL_updateNewMessage observer API; exteraless gates update hooks behind messages.read.
10. [exDesktop native message renderer](https://github.com/metawka/exDesktop/blob/v7.5.1.2/Telegram/SourceFiles/history/view/history_view_message.cpp#L1841) — HistoryView::Message::draw.
11. [exDesktop message-ingress candidate](https://github.com/metawka/exDesktop/blob/v7.5.1.2/Telegram/SourceFiles/history/history.cpp#L676) — History::addNewMessage; callers must be filtered to distinguish live updates from history hydration.
12. [Telegram TDLib](https://core.telegram.org/tdlib) — Telegram's client library, not a host-client bubble rendering plugin API.

## Recommendation

Keep Windows marked **unsupported** until exDesktop publishes a real bubble renderer hook. Treat Android as a research prototype only. Before enabling it on any account, first validate the exact client version and render geometry in a synthetic/test-only environment; then re-audit the source and permissions on every exteraless update. Do not connect this adapter to the core evaluator or automatically populate it from real chats until the separate privacy and data-flow design is reviewed.
