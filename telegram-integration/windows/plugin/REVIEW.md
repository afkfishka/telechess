# Canonical Windows plugin packaging review

The Python adapter installs its embedded runtime in the exDesktop plugin-data folder and consumes Brilliant-specific native events. `windows/brilliant_plugin.py` is the canonical source **template**; `windows/build_plugin.py` generates the single installable `.plugin` by replacing `_RUNTIME_SOURCE = {}` with a populated dictionary of generated Python modules. The release is intentionally different from the source template.

Review scope: SDK 1.4.6.5 loading behavior in the isolated native source, plugin metadata and sandbox, canonical Python adapter, launcher scripts, packaged release and synthetic history/opt-in tests. This review changed the canonical Python adapter, launcher, tests and plugin documentation, then rebuilt `dist/brilliant_telegram_windows.plugin`. The C++ native patch, header, E: staging and dependency/EXE builds were not changed.

## Packaging contract: verified

- The empty `_RUNTIME_SOURCE = {}` in the source template is required: the builder replaces exactly one occurrence with a deterministic `repr(dict)` containing three modules.
- The release is checked against the exact template substitution and every generated module against its local source (including import rewrites). The builder produces identical SHA-256 digests on successive builds.
- `dist` contains only `brilliant_telegram_windows.plugin`. The builder creates no separate `brilliant_runtime.zip` in `dist`. The installed-layout tests verify that the generated modules load from the plugin-owned runtime directory.

## Native host privacy limitation

1. **The generic Telegram update still carries full message text to other plugins** (native patch NotifyNewMessage).
   - **What this is:** The Brilliant adapter ignores generic updateNewMessage before inspecting its fields and analyzes only Brilliant-specific events after chat opt-in.
   - **Problem:** The native host still constructs MessageToJson and dispatches generic updateNewMessage to every plugin callback before the Brilliant chatEnabled gate. This plugin's early return protects its own inference, but does not stop other installed plugins from receiving the generic payload while this chat is off.
   - **Fix:** Worker-1/prime must decide whether generic host-wide delivery is an accepted SDK behavior. If strict per-chat privacy is required across plugins, gate or minimize the generic payload at the native host boundary.
   - **If we skip it:** Other plugins may inspect message text even when the Brilliant mode is off.

## Remaining verification

2. **Callable bridge methods are not a runtime health check** (windows/brilliant_plugin.py).
   - **What this is:** _require_native_patch() checks that three _extera attributes are callable.
   - **Problem:** _native_call() suppresses runtime exceptions after load. A callable method with a mismatched signature or failed repaint can silently lose badges.
   - **Fix:** Add a versioned native handshake or a host smoke test for enable, badge set/erase, repaint and unload.
   - **If we skip it:** The plugin may load but badges may never appear.

3. **History actions cover only messages already loaded in memory** (windows/brilliant_plugin.py).
   - **What this is:** The selected-message menu uses a 36-row native snapshot; the separate chat action `brilliant.review_loaded_history` accepts chronological rows from the clicked chat's loaded `History::blocks` after opt-in and explicit click.
   - **Limit:** The controller accepts at most 5,000 rows and 40 targets per review call. The adapter schedules up to 20 targets per batch, stops on opt-out, edits/deletes, unload or inference failure. Neither action fetches older Telegram history.
   - **Verification:** Native C++ integration and real-loaded-history volume still require installed-host testing.

4. **Automatic arrival events cover unread messages only** (Telegram/SourceFiles/data/data_session.cpp).
   - **What this is:** The native NotifyNewMessage hook feeds Brilliant's opt-in event path.
   - **Problem:** Upstream calls NotifyNewMessage only when NewMessageType::Unread. Outgoing or already-read arrival events do not enter the automatic path.
   - **Fix:** Confirm that unread incoming messages are the intended automatic scope; otherwise add a separate native arrival event with the same opt-in gate.
   - **If we skip it:** Users may assume every newly appearing message is analyzed automatically.

5. **The source version is still marked as a PoC** (windows/brilliant_plugin.py).
   - **What this is:** Metadata currently says 0.2.0-poc.
   - **Problem:** That is honest for the current uncompiled state but not a final product release version.
   - **Fix:** Bump the version only after native build, packaging and installed-host tests pass.
   - **If we skip it:** Users may mistake an unfinished build for a final release.

## Verified

- file_utils.get_plugin_dir(plugin_id) is a real SDK API and returns the plugin-owned .data/<plugin_id> directory. SDK docs allow read/write in the plugin's own directory without files permission.
- Canonical metadata now declares only messages.read. No files, network, hooks, native, messages.send or process permission is declared.
- The runtime bundle contains brilliant_embedded_controller.py, brilliant_local_engine.py and brilliant_app_core.py, generated from the corresponding canonical controller/local_engine/app_core sources. The embedded controller imports the embedded local engine; it no longer imports model_launcher/subprocess.
- All three generated runtime modules import successfully from a simulated installed plugin-data directory with the sandbox environment stripped and without a files permission.
- brilliant_local_engine._loopback_endpoint() accepts only HTTP loopback IP literals; no remote host or cloud fallback is present in the local backend.
- Missing native bridge methods cause _require_native_patch() to raise before controller creation.
- The updated Brilliant-only identity contract uses a stable `session.uniqueId()` decimal string and typed `PeerId.value` rather than a transient account index or bare dialog ID. Python rejects float-valued identity fields and stores opt-in only under `chat_modes_v2`, never migrating the old index-based `chat_modes` keys. The native patch escapes badge tooltip text with QString::toHtmlEscaped(); native JSON string precision must still be verified after integration.
- The Python adapter now rejects native context rows whose explicit dialog_id differs from the selected peer.
- The native opt-in event seeds at most 30 already-rendered messages; the controller rejects unconfirmed seeding and performs no inference for the seed itself.
- exDesktop SDK documents .plugin as a supported single-file plugin format.
- **Source-confirmed path correction, 2026-12-12:** `exd_plugins.cpp::DataPath()` returns `<workdir>/tdata/plugins/`, but `Start()` passes `DataPath() + "plugins"` to `extera_host._init()`. Actual Windows discovery path is therefore `<workdir>/tdata/plugins/plugins/<id>.plugin`, with installed data under `plugins/plugins/.data/<id>/runtime` and trust state under `plugins/settings/_trusted.json`. The launcher initially copied one level too high. Prime corrected `launch_integrated_windows.py` to `TEST_PROFILE / "tdata" / "plugins" / "plugins" / source.name`; the scoped test `test_plugin_installs_into_actual_exdesktop_sdk_scan_directory` passes. These path checks prove discovery eligibility, not actual plugin activation.
- SDK trust gate: `_blocked_reason()` returns `UNKNOWN_SOURCE` by default if the file has not been explicitly trusted. `extera_host.load_all()` may register its metadata while `Record.info().loaded` remains false. `messages.read` in metadata is a declared capability, not evidence of granted permission. Never seed the isolated `_trusted.json` or enable `plugins_unknown_sources` automatically as a test shortcut.
- Source-confirmed account-free proof boundary: `core/application.cpp` calls `Exd::Plugins::Start()` before using chats, and `extera_host._activate_core_inner()` logs `plugin brilliant_telegram_windows loaded` only after successful `on_plugin_load()`. The C++ `NativeLog()` prefixes this with `Plugins: `. In the runtime's `list` record require `loaded=true`, `trusted=true`, `enabled=true`, `safe_mode=false`, `error=null`. The ordinary plugin-manager UI takes a `Window::SessionController*`; a brand-new account-free profile has no source-confirmed UI path to approve trust. Thus a live **positive** load result without prior explicit trust cannot be asserted. Synthetic host tests validate code paths but do not prove production activation.
- The account-free `--synthetic` launcher path runs all offline tests without loading an EXE, GGUF, server or Telegram profile. `--check` validates the built `.plugin` manifest, version, permissions and isolated workdir; it does not claim successful host activation.

## Not checked

- No full C++ compile, real exDesktop plugin installation/reload, actual sandbox prompts, live Qt repaint, Telegram login/chat, local llama-server process, LLM inference or real-message data.

## Validation results

- tests/test_packaged_plugin.py: 20/20 passed, including new 45-message sequential history batches, per-account opt-in, opt-out cancellation, precise decimal IDs above 2^53, old-settings rejection and exact source-template-to-release substitution.
- tests/test_launcher_contract.py: 4/4 passed, including manifest tampering, isolated profile rejection and account-free synthetic CLI path.
- windows/test_native_patch.py: 19/19 passed, including deterministic rebuild and the absence of an external runtime ZIP.
- windows/validation: 16/16, shared/controller: 12/12, shared/security: 27/27. Combined single-process offline regression: **98/98 PASS** (2026-12-12, 0.748 s) through the Windows `.cmd` entry point, which now uses CRLF and preserves its exit status.
- The first combined run exposed an import-cache leak in a packaged-plugin test: `brilliant_local_engine` remained in `sys.modules`, causing a validation test to attempt a localhost connection and time out. The test now restores the original module and `sys.path`, and the rerun passed without HTTP. No Telegram, llama-server, account or model was started.
- **Latest read-only audit, 2026-12-12:** `python -B -m unittest discover -s telegram-integration/windows/plugin/tests -p 'test_*.py' -v`: **26/26 PASS**, including the corrected launcher scan path. The full `--synthetic` suite was deliberately not rerun because `windows/test_native_patch.py::test_release_build_is_deterministic` invokes `builder.build()` and writes the release file. No C++ builds, staging files, live account, or Telegram client were touched.

Verdict: Python packaging passes offline tests. A working Telegram product still requires a successful native C++ build and an installed-host check of badge painting, hit-testing, menu actions and opt-in behavior.
