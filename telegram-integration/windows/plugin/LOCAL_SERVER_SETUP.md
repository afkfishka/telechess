# Windows local llama.cpp server

The canonical Telegram plugin uses only http://127.0.0.1:8080. It never starts a process, downloads a model, or falls back to cloud inference.

## Start the existing project launcher manually

Open a normal PowerShell window. This uses the project's existing product/model_launcher.py; it chooses CUDA only when the existing GPU/runtime and free-memory checks pass, otherwise CPU. It binds only to 127.0.0.1, uses port 8080, one slot and context 4096, disables the web UI, reasoning and server logs, and closes only the process it started.

```powershell
Set-Location "$HOME\Documents\Chat to Codex\БРИИИЛИАНТ\product"
python -c "from model_launcher import start_local_model, stop_local_model; print(start_local_model(endpoint='http://127.0.0.1:8080', variant='4B')); input('Сервер работает. Нажми Enter после завершения проверки...'); stop_local_model()"
```

For the smaller model, change variant='4B' to variant='2B'. The launcher uses the already-present GGUF files and binaries; it does not download replacements.

Keep this PowerShell window open while the plugin is using the model. Press Enter in that same window to stop a server started by this same command. If the launcher reports that port 8080 was already healthy, this invocation does not own that process and stop_local_model() will leave it running. Do not start a second server if port 8080 is already occupied.

## Check readiness

In a second PowerShell window:

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8080/health" -TimeoutSec 3
Invoke-RestMethod -Uri "http://127.0.0.1:8080/v1/models" -TimeoutSec 3
```

The first request should return a healthy status; the second should list the loaded local model. These checks are optional and do not send Telegram data.

## Sandbox and privacy

- The plugin manifest does not request the global network permission. The SDK documentation says localhost connections are allowed; private LAN addresses require a separate LAN permission.
- The sandbox source has a per-host lan decision path for local hosts. If the client shows a prompt for localhost, allow only localhost/127.0.0.1; never grant access to a LAN IP for this workflow.
- If localhost access is denied, the analysis fails closed. No cloud endpoint is attempted.
- Never bind the server to 0.0.0.0, a LAN address or a public interface. Do not add a tunnel or reverse proxy.
- The plugin does not read Telegram tdata, send messages, or write message text to disk/logs.
- No server, Telegram client, login or model was started during this documentation/test task.
