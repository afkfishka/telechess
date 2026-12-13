"""Owned loopback broker for Telegram's explicit ChatGPT mode.

The process uses the existing Brilliant OAuth registration/DPAPI store. No OAuth
credentials or Telegram identities are returned to the embedded plugin.
"""
from __future__ import annotations

import contextlib
from datetime import datetime, timezone
import hmac
import io
import json
import os
from pathlib import Path
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "cloud-research/windows-siwc"))
sys.path.insert(0, str(ROOT / "product"))
import siwc_windows as siwc
from local_engine import SYSTEM_PROMPT, prepare_context, _validate_result

MAX_BODY = 128_000
MAX_JOBS = 8


class CloudError(RuntimeError):
    pass


def wait_for_budget(cancel):
    """Wait for the actual recorded submission spacing, not controller start time."""
    while True:
        if cancel.is_set():
            raise CloudError("cancelled")
        with siwc.process_lock(siwc.LEDGER_LOCK):
            entries = siwc._read_ledger_unlocked()["entries"]
            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            if sum(e["at"].startswith(today) for e in entries) >= siwc.MAX_ATTEMPTS_PER_DAY:
                raise CloudError("daily_safety_limit")
            delay = (siwc.MIN_ATTEMPT_SPACING_SECONDS - (time.time() - entries[-1]["epoch"])
                     if entries else 0)
        if delay <= 0:
            return
        if delay > siwc.MIN_ATTEMPT_SPACING_SECONDS + 1:
            raise CloudError("clock_changed")
        if cancel.wait(min(delay + 0.05, 1.0)):
            raise CloudError("cancelled")


def catalog_for(session):
    data = siwc.http_json(siwc.API_ROOT + "/models", access_token=session["access_token"])
    rows = data.get("models")
    if not isinstance(rows, list):
        raise CloudError("catalog")
    result = []
    for row in rows:
        if not isinstance(row, dict) or row.get("visibility") != "list":
            continue
        slug = row.get("slug")
        if not isinstance(slug, str) or not 1 <= len(slug) <= 128:
            continue
        name = row.get("display_name", slug)
        result.append({"slug": slug, "name": name[:128] if isinstance(name, str) else slug})
    if not result:
        raise CloudError("catalog")
    return result[:100]


def anonymize(messages, target):
    """Use ephemeral ordinal IDs and speaker aliases; never send Telegram IDs/names."""
    if type(target) is not int or not isinstance(messages, list) or not 1 <= len(messages) <= 36:
        raise CloudError("invalid_context")
    if any(not isinstance(m, dict) or set(m) != {"id", "who", "text"}
           or type(m["id"]) is not int or not 0 < m["id"] < (1 << 56)
           or not isinstance(m["who"], str) or not isinstance(m["text"], str)
           for m in messages):
        raise CloudError("invalid_context")
    original = prepare_context(messages, target)
    aliases = {}
    reverse_ids = {}
    reverse_authors = {}
    rows = []
    for index, row in enumerate(original["messages"], 1):
        speaker = aliases.setdefault(row["who"], "Участник " + str(len(aliases) + 1))
        reverse_authors[speaker] = row["who"]
        reverse_ids[index] = row["id"]
        rows.append({"id": index, "who": speaker, "text": row["text"]})
    ordinal = next(k for k, v in reverse_ids.items() if v == target)
    context = prepare_context(rows, ordinal)
    content = json.dumps(context, ensure_ascii=False, separators=(",", ":"))
    if len(content.encode("utf-8")) > 16_000:
        raise CloudError("context_too_large")
    return context, content, reverse_ids, reverse_authors


def infer(messages, target, model, fingerprint, cancel):
    try:
        context, content, ids, authors = anonymize(messages, target)
    except CloudError:
        raise
    except (ValueError, TypeError, RuntimeError):
        raise CloudError("invalid_context") from None
    with siwc.process_lock(siwc.REQUEST_LOCK, timeout=0.3):
        if cancel.is_set():
            raise CloudError("cancelled")
        try:
            session = siwc.get_session_with_access()
        except Exception:
            raise CloudError("auth_or_catalog") from None
        if not hmac.compare_digest(siwc.account_fingerprint(session), fingerprint):
            raise CloudError("account_changed")
        try:
            available = {r["slug"] for r in catalog_for(session)}
        except Exception:
            raise CloudError("auth_or_catalog") from None
        if model not in available:
            raise CloudError("model_unavailable")
        payload = {"model": model, "store": False, "stream": True,
                   "instructions": SYSTEM_PROMPT + " Верни только JSON без Markdown.",
                   "input": [{"role": "user", "content": content}]}
        if len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) > 24_000:
            raise CloudError("context_too_large")
        wait_for_budget(cancel)
        if cancel.is_set():
            raise CloudError("cancelled")
        # No Telegram account, peer, message ID, name, or content in usage ledger.
        try:
            attempt = siwc.begin_attempt("telegram-opt-in", model, session)
        except Exception as exc:
            safe = str(exc) if isinstance(exc, siwc.SIWCError) else ""
            code = ("daily_safety_limit" if safe.startswith("Local safety limit") else
                    "spacing_limit" if safe.startswith("Local request spacing limit") else "ledger_unavailable")
            raise CloudError(code) from None
        try:
            raw, completed = siwc.response_request(payload, session["access_token"], cancel)
        except siwc.UnknownResponseOutcome as exc:
            siwc.finish_attempt(attempt, "unknown", exc.response_metadata)
            raise CloudError("unknown_outcome") from None
        except Exception as exc:
            siwc.finish_attempt(attempt, "cancelled" if cancel.is_set() else "failed")
            # Only machine-safe classes; never return a provider body or exception.
            safe = str(exc) if isinstance(exc, siwc.SIWCError) else ""
            code = ("http_401" if safe.startswith("ChatGPT HTTP 401:") else
                    "http_403" if safe.startswith("ChatGPT HTTP 403:") else
                    "plan_limit" if safe.startswith("ChatGPT plan/app limit reached") else
                    "provider_rejected")
            raise CloudError(code) from None
        siwc.finish_attempt(attempt, "completed", completed)
        if cancel.is_set():
            raise CloudError("cancelled")
        try:
            result = _validate_result(json.loads(raw), context)
        except Exception:
            raise CloudError("invalid_model_output") from None
        result["target_message_id"] = ids[result["target_message_id"]]
        result["author"] = authors[result["author"]]
        result["evidence_ids"] = [ids[n] for n in result["evidence_ids"]]
        return result


class Broker:
    def __init__(self):
        self.lock = threading.RLock()
        self.jobs = {}
        self.grant = None
        self.catalog = []
        self.fingerprint = None
        self.cancelled_jobs = {}
        self.stats = {"started": 0, "validated": 0, "failed": 0, "cancelled": 0,
                      "last_error": "", "last_category": "", "last_model": ""}

    def _revoke(self, except_job=None):
        self.grant = None
        for job in self.jobs.values():
            if job["kind"] == "infer" and job is not except_job:
                job["cancel"].set()

    def dispatch(self, command, data):
        with self.lock:
            now = time.monotonic()
            self.cancelled_jobs = {k: v for k, v in self.cancelled_jobs.items() if now - v < 60}
            for key, job in tuple(self.jobs.items()):
                if job["done"] and now - job["finished"] > 60:
                    self.jobs.pop(key, None)
            if command == "ping":
                return {"ready": True}
            if command == "status":
                return {"armed": self.grant is not None, **self.stats}
            if command == "poll":
                key = data.get("job")
                job = self.jobs.get(key)
                if job is None:
                    raise CloudError("job_missing")
                if not job["done"]:
                    return {"done": False}
                self.jobs.pop(key)
                return {"done": True, **job["result"]}
            if command == "cancel":
                key = data.get("job")
                if not isinstance(key, str) or not 20 <= len(key) <= 80:
                    raise CloudError("invalid_request")
                job = self.jobs.get(key)
                if job:
                    job["cancel"].set()
                elif len(self.cancelled_jobs) < 128:
                    self.cancelled_jobs[key] = now
                return {"ok": True}
            if command == "disarm":
                if self.grant and data.get("grant") == self.grant["key"]:
                    self._revoke()
                return {"ok": True}
            if command == "arm":
                if (data.get("confirm") is not True or data.get("credits_disabled") is not True
                        or not self.fingerprint or data.get("model") not in
                        {row["slug"] for row in self.catalog}):
                    raise CloudError("consent_required")
                self._revoke()
                key = secrets.token_urlsafe(32)
                self.grant = {"key": key, "model": data["model"], "account": self.fingerprint}
                return {"grant": key}
            if command not in ("connect", "login", "infer", "logout"):
                raise CloudError("unknown_command")
            active = [j for j in self.jobs.values() if not j["done"]]
            if len(self.jobs) >= MAX_JOBS or (active and
                    (command != "logout" or any(j["kind"] != "infer" for j in active))):
                raise CloudError("busy")
            grant = None
            key = data.get("job_id", secrets.token_urlsafe(24))
            if not isinstance(key, str) or not 20 <= len(key) <= 80 or key in self.jobs:
                raise CloudError("invalid_request")
            if key in self.cancelled_jobs:
                raise CloudError("cancelled")
            if command == "infer":
                if not self.grant or data.get("grant") != self.grant["key"]:
                    raise CloudError("consent_required")
                grant = self.grant.copy()
                self.stats["started"] += 1
                self.stats["last_model"] = grant["model"]
            else:
                self._revoke()
                self.catalog = []
                self.fingerprint = None
            job = {"kind": command, "cancel": threading.Event(), "done": False}
            self.jobs[key] = job

        def work():
            try:
                if command == "login":
                    # Existing official browser flow; its email output is not logged.
                    with contextlib.redirect_stdout(io.StringIO()):
                        siwc.login()
                if job["cancel"].is_set():
                    raise CloudError("cancelled")
                if command == "logout":
                    deadline = time.monotonic() + 200
                    while True:
                        with self.lock:
                            pending = any(not j["done"] for j in active)
                        if not pending:
                            break
                        if job["cancel"].wait(0.1) or time.monotonic() >= deadline:
                            raise CloudError("logout_pending")
                    if job["cancel"].is_set():
                        raise CloudError("cancelled")
                    with contextlib.redirect_stdout(io.StringIO()):
                        siwc.logout()
                    result = {"ok": True}
                elif command in ("connect", "login"):
                    session = siwc.get_session_with_access()
                    rows = catalog_for(session)
                    with self.lock:
                        if job["cancel"].is_set():
                            raise CloudError("cancelled")
                        self.catalog = rows
                        self.fingerprint = siwc.account_fingerprint(session)
                    result = {"ok": True, "models": rows}
                else:
                    value = infer(data.get("messages"), data.get("target"), grant["model"],
                                  grant["account"], job["cancel"])
                    result = {"ok": True, "answer": value}
            except Exception as exc:
                # Never surface provider bodies, prompts, OAuth identity or tokens.
                code = str(exc) if isinstance(exc, CloudError) else (
                    "auth_or_catalog" if command != "infer" else "request_failed")
                if code not in {"catalog","invalid_context","context_too_large","cancelled",
                                "account_changed","model_unavailable","unknown_outcome",
                                "provider_rejected","auth_or_catalog","request_failed",
                                "http_401","http_403","plan_limit","daily_safety_limit",
                                "clock_changed","spacing_limit","ledger_unavailable",
                                "invalid_model_output","logout_pending"}:
                    code = "request_failed"
                result = {"ok": False, "error": code}
                if command == "infer" and not job["cancel"].is_set():
                    with self.lock:
                        if self.grant and self.grant["key"] == grant["key"]:
                            self._revoke(except_job=job)
            finally:
                # No retained request data after this worker finishes.
                data.clear()
                with self.lock:
                    if job["cancel"].is_set():
                        result = {"ok": False, "error": "cancelled"}
                    if command == "infer":
                        if result.get("ok"):
                            self.stats["validated"] += 1
                            self.stats["last_category"] = result["answer"]["category"]
                            self.stats["last_error"] = ""
                        else:
                            error = result["error"]
                            self.stats["cancelled" if error == "cancelled" else "failed"] += 1
                            self.stats["last_error"] = error
                            self.stats["last_category"] = ""
                    job.update(done=True, finished=time.monotonic(), result=result)
        threading.Thread(target=work, daemon=True).start()
        return {"job": key}


def main():
    key = os.environ.pop("BRILLIANT_CLOUD_KEY", "")
    if len(key) < 40:
        return 2
    state = Broker()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def do_POST(self):
            try:
                if (self.client_address[0] != "127.0.0.1" or self.headers.get("Origin")
                        or self.headers.get("Content-Type") != "application/json"):
                    self.send_error(403)
                    return
                if self.path != "/hello" and not hmac.compare_digest(
                        self.headers.get("Authorization", ""), "Bearer " + key):
                    self.send_error(403)
                    return
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= MAX_BODY:
                    self.send_error(413)
                    return
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise CloudError("invalid_request")
                if self.path == "/hello":
                    nonce = data.get("nonce")
                    if set(data) != {"nonce"} or not isinstance(nonce, str) or not 20 <= len(nonce) <= 80:
                        raise CloudError("invalid_challenge")
                    result = {"proof": hmac.new(key.encode(), ("hello:" + nonce).encode(),
                                               "sha256").hexdigest()}
                elif self.path == "/shutdown":
                    with state.lock:
                        state._revoke()
                    result = {"ok": True}
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                else:
                    result = state.dispatch(self.path.removeprefix("/"), data)
            except CloudError as exc:
                result = {"ok": False, "error": str(exc)}
            except Exception:
                result = {"ok": False, "error": "invalid_request"}
            raw = json.dumps(result, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            try:
                self.wfile.write(raw)
            except OSError:
                pass

    class Server(ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = False

        def get_request(self):
            sock, address = super().get_request()
            sock.settimeout(4)
            return sock, address

    with Server(("127.0.0.1", 0), Handler) as server:
        print(server.server_port, flush=True)
        server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())

