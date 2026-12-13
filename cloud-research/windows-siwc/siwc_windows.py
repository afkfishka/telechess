"""Windows-only local SIWC proof of concept for fictional BRIILLIANT v4 cases.

OAuth: official dynamic-agent registration and PKCE in the system browser.
Inference: direct Responses API using explicitly consented ChatGPT plan usage.
No ChatGPT-app scraping, API key, Telegram integration or automatic cloud calls.
Credentials are DPAPI-protected under current user's LOCALAPPDATA.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
import ctypes
from datetime import datetime, timezone
import hashlib
import hmac
import itertools
import json
import msvcrt
import os
import queue
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

try:
    import jwt
except ImportError:
    jwt = None


AUTH_ROOT = "https://auth.openai.com"
API_ROOT = "https://api.openai.com/v1"
AUTH_URI = AUTH_ROOT + "/api/accounts/authorize"
TOKEN_URI = AUTH_ROOT + "/api/accounts/oauth/token"
DISCOVERY_URI = AUTH_ROOT + "/.well-known/openid-configuration"
SCOPE = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
NEEDED_SCOPE = {"resource.invoke", "chatgpt.tokens.use.direct"}
AGENT_NAME = "БРИИИЛИАНТ"
MAX_INPUT = 16_000  # guard against accidental large uploads
MAX_OUTPUT = 12_000  # client-side cap; preview does not accept max_output_tokens
MAX_ATTEMPTS_PER_DAY = 8  # local safety limit, NOT an official ChatGPT plan limit
MIN_ATTEMPT_SPACING_SECONDS = 30  # prevents rapid accidental repeated submissions
MAX_SSE_EVENT = 128_000
MAX_SSE_LINES = 1200
MAX_SSE_BYTES = 1_500_000
MAX_SSE_SECONDS = 180

PROJECT = Path(__file__).resolve().parents[2]
SOURCE = PROJECT / "android-benchmark" / "holdout_v4.json"
STORAGE = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Briilliant" / "siwc-windows"
STATE_FILE = STORAGE / "host.json"
SESSION_FILE = STORAGE / "session.dpapi"
LEDGER_FILE = STORAGE / "local-usage.dpapi"
SESSION_LOCK = STORAGE / "session.lock"
REQUEST_LOCK = STORAGE / "request.lock"
LEDGER_LOCK = STORAGE / "ledger.lock"
GUI_LOCK = STORAGE / "gui.lock"


class SIWCError(RuntimeError):
    """Public diagnostics. Never include secret tokens or raw HTTP bodies."""
    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class UnknownResponseOutcome(SIWCError):
    """HTTP request reached a response, but completion/plan usage is uncertain."""
    def __init__(self, message: str, *, response_metadata: dict | None = None):
        super().__init__(message)
        # Metadata is usage-only; never retain or log provider response content.
        self.response_metadata = response_metadata


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """Prevent bearer credentials from being forwarded to redirect destinations."""
    def redirect_request(self, request, fp, code, message, headers, newurl):
        return None


_OFFICIAL_OPENER = urllib.request.build_opener(_NoRedirects())


def _open_request(request, *, timeout):
    return _OFFICIAL_OPENER.open(request, timeout=timeout)


class DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _blob(data: bytes):
    buf = ctypes.create_string_buffer(data, len(data) + 1)
    return DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))), buf


def windows_protect(data: bytes, decrypt: bool = False) -> bytes:
    """Windows DPAPI, bound to this Windows user. No application password."""
    if sys.platform != "win32":
        raise SIWCError("DPAPI available only on Windows; token storage disabled")
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    input_blob, buffer = _blob(data)
    output_blob = DATA_BLOB()
    crypt.CryptProtectData.argtypes = [
        ctypes.POINTER(DATA_BLOB), wintypes.LPCWSTR,
        ctypes.POINTER(DATA_BLOB), ctypes.c_void_p, ctypes.c_void_p,
        wintypes.DWORD, ctypes.POINTER(DATA_BLOB),
    ]
    crypt.CryptProtectData.restype = wintypes.BOOL
    crypt.CryptUnprotectData.argtypes = [
        ctypes.POINTER(DATA_BLOB), ctypes.c_void_p,
        ctypes.POINTER(DATA_BLOB), ctypes.c_void_p, ctypes.c_void_p,
        wintypes.DWORD, ctypes.POINTER(DATA_BLOB),
    ]
    crypt.CryptUnprotectData.restype = wintypes.BOOL
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    # CryptUnprotectData description output is LPWSTR*, pass nullptr.
    args = ([ctypes.byref(input_blob), None, None, None, None, 1, ctypes.byref(output_blob)]
            if decrypt else
            [ctypes.byref(input_blob), None, None, None, None, 1, ctypes.byref(output_blob)])
    if not fn(*args):
        raise SIWCError(f"Windows DPAPI failed: {ctypes.get_last_error()}")
    try:
        return ctypes.string_at(output_blob.pbData, output_blob.cbData)
    finally:
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        kernel.LocalFree(ctypes.cast(output_blob.pbData, ctypes.c_void_p))


def _write_atomic(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + secrets.token_hex(8) + ".tmp")
    try:
        with temporary.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def process_lock(path: Path, timeout: float = 10.0):
    """Cross-process mutex for a single Windows user, released on process death."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        raise SIWCError("Windows locking is available only on Windows")
    deadline = time.monotonic() + timeout
    with path.open("a+b") as fp:
        while True:
            fp.seek(0)
            try:
                msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise SIWCError("Another process is using the ChatGPT connection; try later") from None
                time.sleep(0.10)
        try:
            yield
        finally:
            fp.seek(0)
            msvcrt.locking(fp.fileno(), msvcrt.LK_UNLCK, 1)


def _read_ledger_unlocked() -> dict:
    if not LEDGER_FILE.exists():
        return {"version": 1, "entries": []}
    try:
        data = json.loads(windows_protect(LEDGER_FILE.read_bytes(), decrypt=True))
    except (ValueError, UnicodeDecodeError, OSError):
        raise SIWCError("Local usage ledger cannot be decrypted; no new requests allowed") from None
    if data.get("version") != 1 or not isinstance(data.get("entries"), list):
        raise SIWCError("Invalid local usage ledger; no new requests allowed")
    return data


def _write_ledger_unlocked(ledger: dict):
    _write_atomic(LEDGER_FILE, windows_protect(
        json.dumps(ledger, ensure_ascii=False, separators=(",", ":")).encode("utf-8")))


def account_fingerprint(session: dict) -> str:
    """Non-reversible account label. Actual OAuth identity stays in DPAPI."""
    identity = session.get("client_id", "") + ":" + session.get("sub", "")
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]


def ledger_snapshot() -> dict:
    """Local history is not the ChatGPT Plus quota; only API-reported usage counts."""
    with process_lock(LEDGER_LOCK):
        ledger = _read_ledger_unlocked()
    entries = ledger["entries"]
    total = {"attempts": len(entries),
             "completed": sum(e["status"] == "completed" for e in entries),
             "failed": sum(e["status"] == "failed" for e in entries),
             "cancelled": sum(e["status"] == "cancelled" for e in entries),
             "unknown": sum(e["status"] == "unknown" for e in entries),
             "in_progress": sum(e["status"] == "started" for e in entries)}
    for key in ("input_tokens", "output_tokens", "total_tokens"):
        vals = [e["usage"][key] for e in entries if isinstance(e.get("usage"), dict)
                and isinstance(e["usage"].get(key), int) and e["usage"][key] >= 0]
        total[key] = sum(vals)
        total[key + "_reports"] = len(vals)
    total["last_entries"] = [
        {k: entry[k] for k in ("at", "case_id", "model", "status") if k in entry}
        for entry in entries[-8:]
    ]
    return total


def begin_attempt(case_id: str, model: str, session: dict) -> str:
    """Persist an attempt before networking, including eventual crash/unknown usage."""
    now = datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    with process_lock(LEDGER_LOCK):
        ledger = _read_ledger_unlocked()
        entries = ledger["entries"]
        if sum(e["at"].startswith(today) for e in entries) >= MAX_ATTEMPTS_PER_DAY:
            raise SIWCError(
                f"Local safety limit {MAX_ATTEMPTS_PER_DAY} cloud attempts/day reached; not a Plus quota."
            )
        if entries:
            last = entries[-1].get("epoch", 0)
            if time.time() - last < MIN_ATTEMPT_SPACING_SECONDS:
                raise SIWCError("Local request spacing limit; no new cloud request was sent")
        key = secrets.token_hex(16)
        entries.append({
            "id": key, "at": now.isoformat(), "epoch": time.time(),
            "account": account_fingerprint(session), "model": model, "case_id": case_id,
            "status": "started", "usage": None
        })
        _write_ledger_unlocked(ledger)
    return key


def finish_attempt(key: str, status: str, response: dict | None = None):
    if status not in {"completed", "failed", "cancelled", "unknown"}:
        raise ValueError("Invalid local attempt status")
    usage = (response or {}).get("usage") if response else None
    if not isinstance(usage, dict):
        usage = None
    else:
        usage = {k: usage.get(k) for k in ("input_tokens", "output_tokens", "total_tokens")
                 if type(usage.get(k)) is int and usage[k] >= 0}
    with process_lock(LEDGER_LOCK):
        ledger = _read_ledger_unlocked()
        found = [e for e in ledger["entries"] if e.get("id") == key]
        if len(found) != 1 or found[0]["status"] != "started":
            raise SIWCError("Unknown or previously finalized local cloud attempt")
        found[0]["status"] = status
        found[0]["usage"] = usage or None
        found[0]["ended_at"] = datetime.now(timezone.utc).isoformat()
        _write_ledger_unlocked(ledger)


def host_id() -> str:
    STORAGE.mkdir(parents=True, exist_ok=True)
    if STATE_FILE.exists():
        existing = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        identifier = existing.get("ext_agent_host_id", "")
        if not identifier.startswith("urn:uuid:"):
            raise SIWCError("Invalid host ID; refuse to change existing registration")
        uuid.UUID(identifier.removeprefix("urn:uuid:"))
        return identifier
    identifier = "urn:uuid:" + str(uuid.uuid4())
    _write_atomic(STATE_FILE, json.dumps({"ext_agent_host_id": identifier}).encode("utf-8"))
    return identifier


def read_session() -> dict | None:
    if not SESSION_FILE.exists():
        return None
    return json.loads(windows_protect(SESSION_FILE.read_bytes(), decrypt=True).decode("utf-8"))


def save_session(session: dict):
    if not session.get("client_id", "").startswith("oaiapp_"):
        raise SIWCError("Refusing to store invalid issued OAuth client id")
    _write_atomic(SESSION_FILE, windows_protect(json.dumps(session, ensure_ascii=False).encode("utf-8")))


def invalidate_access_token_if_current(access_token: str):
    """Prevent reusing a revoked access token while retaining verified identity."""
    with process_lock(SESSION_LOCK):
        current = read_session()
        if current and current.get("access_token") == access_token:
            current.update(access_token=None, refresh_token=None, expires_at=0,
                           scopes=[], refresh_pending=False, id_token=None)
            save_session(current)


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def auth_parameters(host: str, redirect: str, state: str, nonce: str,
                    verifier: str, prior: dict | None = None) -> dict:
    params = dict(
        client_id=prior["client_id"] if prior else "dynamic_agent_client",
        ext_agent_host_id=host,
        response_type="code",
        redirect_uri=redirect,
        scope=SCOPE,
        resource=API_ROOT,
        state=state,
        nonce=nonce,
        code_challenge_method="S256",
        code_challenge=b64url(hashlib.sha256(verifier.encode("ascii")).digest()),
    )
    if prior:
        if prior.get("id_token"):
            params["id_token_hint"] = prior["id_token"]
        if prior.get("email"):
            params["login_hint"] = prior["email"]
    else:
        params["agent_name_hint"] = AGENT_NAME
    return params


def http_json(url: str, *, data: dict | None = None,
              access_token: str | None = None, timeout: int = 25) -> dict:
    if not (url.startswith(AUTH_ROOT + "/") or url.startswith(API_ROOT + "/")):
        raise SIWCError("Only official OpenAI HTTPS API endpoints are permitted")
    headers = {"Accept": "application/json"}
    body = None
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        body = urllib.parse.urlencode(data).encode("utf-8")
    if access_token:
        headers["Authorization"] = "Bearer " + access_token
    request = urllib.request.Request(url, data=body, headers=headers)
    try:
        with _open_request(request, timeout=timeout) as response:
            return json.loads(response.read(2_000_000))
    except urllib.error.HTTPError as error:
        # NEVER log the response: it might include account/user data.
        if access_token and error.code in (401, 403):
            invalidate_access_token_if_current(access_token)
            raise SIWCError("ChatGPT access or plan permission rejected; reauthorize in browser",
                            status_code=error.code) from None
        raise SIWCError(
            f"OpenAI HTTP {error.code} ({urllib.parse.urlsplit(url).path})",
            status_code=error.code,
        ) from None
    except (urllib.error.URLError, TimeoutError) as error:
        raise SIWCError(f"Network error connecting to OpenAI: {type(error).__name__}") from None


def validate_id_token(token: str, client_id: str, nonce: str | None,
                      expected_subject: str | None = None) -> dict:
    if jwt is None:
        raise SIWCError("Install requirements first: python -m pip install -r requirements.txt")
    discovery = http_json(DISCOVERY_URI)
    if discovery.get("issuer") != AUTH_ROOT:
        raise SIWCError("Unexpected OIDC issuer")
    jwks_url = discovery.get("jwks_uri", "")
    if not jwks_url.startswith(AUTH_ROOT + "/"):
        raise SIWCError("Unexpected JWKS origin")
    try:
        signing_key = jwt.PyJWKClient(jwks_url).get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token, signing_key.key, algorithms=["RS256", "ES256"],
            audience=client_id, issuer=AUTH_ROOT,
            options={"require": ["sub", "exp", "iss", "aud", "iat"]},
            leeway=30,
        )
    except jwt.PyJWTError:
        raise SIWCError("ID token cryptographic validation failed") from None
    audience = claims.get("aud")
    if isinstance(audience, list) and len(audience) > 1 and claims.get("azp") != client_id:
        raise SIWCError("ID token missing authorized party for multiple audiences")
    if claims.get("azp") and claims["azp"] != client_id:
        raise SIWCError("ID token authorized party mismatch")
    if not isinstance(claims.get("sub"), str) or not claims["sub"]:
        raise SIWCError("ID token missing account identity")
    if nonce is not None and not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
        raise SIWCError("OIDC nonce mismatch")
    if expected_subject is not None and claims["sub"] != expected_subject:
        raise SIWCError("Unexpected ChatGPT account; original session untouched")
    return claims


class CallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        address = urllib.parse.urlsplit(self.path)
        if address.path != "/auth/callback":
            self.send_error(404)
            return
        parsed = urllib.parse.parse_qs(address.query, keep_blank_values=True)
        values = {k: v[0] for k, v in parsed.items() if len(v) == 1}
        # Invalid unsolicited callbacks must not consume the only pending
        # authorization attempt. State was generated before listener started.
        if not hmac.compare_digest(str(values.get("state", "")), self.server.expected_state):
            self.send_error(400, "Invalid OAuth state")
            return
        # A callback is one-shot. The server may continue running for a short
        # time after the listening thread delivers its first result.
        if getattr(self.server, "callback_received", False):
            self.send_error(429)
            return
        self.server.callback_received = True
        # Only one callback per listener; no secrets are reflected in HTML.
        try:
            self.server.callback_queue.put_nowait(values)
        except queue.Full:
            self.send_error(429)
            return
        body = "<!doctype html><meta charset=utf-8><title>БРИИИЛИАНТ</title><p>Возврат в приложение. Окно можно закрыть.</p>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))

    def log_message(self, *_):
        # HTTP request path includes OAuth code. Never log it.
        pass


def evaluate_callback(callback: dict, state: str, previous: dict | None) -> tuple[str, str]:
    if not hmac.compare_digest(str(callback.get("state", "")), state):
        raise SIWCError("OAuth state mismatch; ignoring callback")
    if callback.get("error"):
        raise SIWCError("User declined authorization or OpenAI returned an OAuth error")
    code = callback.get("code", "")
    client_id = callback.get("client_id", "")
    if not code or len(code) > 5000:
        raise SIWCError("OAuth code missing")
    if previous:
        if client_id and client_id != previous["client_id"]:
            raise SIWCError("Unexpected client ID for existing account")
        client_id = previous["client_id"]
    elif not client_id or client_id == "dynamic_agent_client":
        raise SIWCError("OAuth dynamic registration did not return an issued client ID")
    if not client_id.startswith("oaiapp_"):
        raise SIWCError("Unrecognized OAuth client ID")
    return code, client_id


def login():
    if sys.platform != "win32":
        raise SIWCError("Use the native Android version on the phone")
    previous = read_session()
    host = host_id()
    state, nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    server = HTTPServer(("127.0.0.1", 0), CallbackHandler)
    server.callback_queue = queue.Queue(maxsize=3)
    server.expected_state = state
    server.callback_received = False
    callback = f"http://127.0.0.1:{server.server_port}/auth/callback"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = AUTH_URI + "?" + urllib.parse.urlencode(
        auth_parameters(host, callback, state, nonce, verifier, previous))
    print("Откроется браузер ChatGPT. Проверь разрешения и согласись только при желании.")
    try:
        if not webbrowser.open(url):
            raise SIWCError("Cannot open system browser; check Windows default browser")
        try:
            values = server.callback_queue.get(timeout=240)
        except queue.Empty:
            raise SIWCError("OAuth callback was not received") from None
    finally:
        server.shutdown()
        server.server_close()
    code, client_id = evaluate_callback(values, state, previous)
    token_data = http_json(TOKEN_URI, data={
        "grant_type": "authorization_code", "client_id": client_id,
        "code": code, "code_verifier": verifier,
        "redirect_uri": callback, "resource": API_ROOT,
    })
    claims = validate_id_token(token_data.get("id_token", ""), client_id, nonce,
                               previous.get("sub") if previous else None)
    scopes = token_data.get("scope", "").split()
    if token_data.get("token_type", "").lower() != "bearer":
        raise SIWCError("OpenAI returned unexpected token type")
    if not token_data.get("access_token"):
        raise SIWCError("OAuth response has no access token")
    try:
        token_ttl = int(token_data["expires_in"])
    except (KeyError, ValueError, TypeError):
        raise SIWCError("OAuth response has no valid expiry") from None
    if not 0 < token_ttl <= 604800:
        raise SIWCError("OAuth token expiry is out of expected bounds")
    # Retain exact account/client mapping; token sharing may be declined.
    session = {
        "client_id": client_id,
        "sub": claims["sub"],
        "email": claims.get("email", ""),
        "host_id": host, "id_token": token_data["id_token"],
        "access_token": token_data["access_token"],
        "refresh_token": token_data.get("refresh_token"),
        "scopes": scopes,
        "expires_at": int(time.time()) + token_ttl,
        "earliest_refresh_at": token_data.get("earliest_refresh_at"),
    }
    with process_lock(SESSION_LOCK):
        current = read_session()
        if previous is None and current is not None:
            raise SIWCError("Another process changed account registration; restart sign-in")
        if previous is not None:
            if current is None or any(current.get(k) != previous.get(k) for k in ("client_id", "sub")):
                raise SIWCError("Account registration changed during OAuth; original account preserved")
        save_session(session)
    print("Вход подтверждён для", claims.get("email") or "<без email>")
    print("Использование лимита ChatGPT:", "РАЗРЕШЕНО" if NEEDED_SCOPE <= set(scopes) else "НЕ РАЗРЕШЕНО")
    if not NEEDED_SCOPE <= set(scopes):
        print("Облачные запросы заблокированы до отдельного согласия в ChatGPT.")


def get_session_with_access() -> dict:
    with process_lock(SESSION_LOCK):
        return _get_session_with_access_locked()


def _get_session_with_access_locked() -> dict:
    session = read_session()
    if not session:
        raise SIWCError("Not signed in. Run: login")
    if not NEEDED_SCOPE <= set(session.get("scopes", [])):
        raise SIWCError("No ChatGPT plan-usage permission. Reauthorize in browser.")
    if not session.get("access_token"):
        raise SIWCError("The ChatGPT connection is signed out or revoked; sign in again.")
    if session.get("refresh_pending"):
        raise SIWCError("Uncertain refresh-token rotation after interruption; sign in again")
    now = time.time()
    if session.get("expires_at", 0) > now + 120:
        return session
    if not session.get("refresh_token"):
        raise SIWCError("Session expired. Run: login")
    earliest = session.get("earliest_refresh_at")
    if earliest is not None:
        try:
            earliest = float(earliest)
        except (ValueError, TypeError):
            try:
                # RFC3339 timestamps may appear in the token refresh window.
                from datetime import datetime
                earliest = datetime.fromisoformat(str(earliest).replace("Z", "+00:00")).timestamp()
            except (ValueError, OverflowError):
                raise SIWCError("Unrecognized OAuth refresh window; sign in again") from None
        if earliest > now:
            if session.get("expires_at", 0) > now:
                return session  # short-lived but valid token, refresh not permitted yet
            raise SIWCError("Token refresh is not permitted yet; sign in again if required")
    # Checkpoint BEFORE rotation: after a crash we cannot safely replay an
    # old one-time refresh token. The user must reauthorize instead.
    session["refresh_pending"] = True
    save_session(session)
    try:
        data = http_json(TOKEN_URI, data={
            "grant_type": "refresh_token", "client_id": session["client_id"],
            "refresh_token": session["refresh_token"], "resource": API_ROOT,
        })
    except SIWCError as exc:
        if exc.status_code in (400, 401, 403):
            session.update(access_token=None, refresh_token=None, scopes=[], expires_at=0,
                           refresh_pending=False)
            save_session(session)
            raise SIWCError("ChatGPT refresh token was rejected; sign in again") from None
        raise SIWCError("OAuth refresh outcome uncertain (network); sign in again") from None
    if not data.get("access_token") or not data.get("refresh_token"):
        raise SIWCError("Token refresh incomplete; original session preserved")
    if data.get("token_type", "Bearer").lower() != "bearer":
        raise SIWCError("Unexpected token type from refresh; original session preserved")
    # If new ID token is supplied, independently verify unchanged account.
    if data.get("id_token"):
        validate_id_token(data["id_token"], session["client_id"], None, session["sub"])
        session["id_token"] = data["id_token"]
    try:
        token_ttl = int(data["expires_in"])
    except (KeyError, ValueError, TypeError):
        raise SIWCError("Refresh token lifetime missing; sign in again") from None
    if not 0 < token_ttl <= 604800:
        raise SIWCError("Refresh token lifetime invalid; sign in again")
    session["access_token"] = data["access_token"]
    session["refresh_token"] = data["refresh_token"]
    session["expires_at"] = int(time.time()) + token_ttl
    session["earliest_refresh_at"] = data.get("earliest_refresh_at")
    if "scope" in data:
        session["scopes"] = data["scope"].split()
    session["refresh_pending"] = False
    save_session(session)
    if not NEEDED_SCOPE <= set(session["scopes"]):
        raise SIWCError("Plan usage permission no longer granted")
    return session


def discover_models() -> list[dict]:
    session = get_session_with_access()
    catalog = http_json(API_ROOT + "/models", access_token=session["access_token"])
    models = catalog.get("models", [])
    if not isinstance(models, list):
        raise SIWCError("Unexpected model catalog")
    return [
        {"slug": item["slug"], "name": item.get("display_name", item["slug"])}
        for item in models
        if isinstance(item, dict) and item.get("visibility") == "list"
        and isinstance(item.get("slug"), str)
    ]


def build_synthetic_payload(case_id: str) -> tuple[dict, dict]:
    """Never include gold, rationale or subjective annotation in cloud input."""
    sys.path.insert(0, str(PROJECT / "android-benchmark"))
    from holdout_eval import RUBRIC, model_input
    corpus = json.loads(SOURCE.read_text(encoding="utf-8"))
    case = next((c for c in corpus if c["id"] == case_id), None)
    if case is None:
        raise SIWCError("Unknown frozen synthetic ID; list IDs in holdout_v4.json")
    inp, _ = model_input(case)
    content = json.dumps(inp, ensure_ascii=False)
    if len(content) > MAX_INPUT:
        raise SIWCError("Scenario exceeds safe prompt length")
    payload = {
        "model": None, "store": False, "stream": True,
        "instructions": RUBRIC,
        "input": [{"role": "user", "content": content}],
        # No temperature/max_output_tokens in current SIWC preview.
        # Do not silently use paid API credentials or hosted tools.
    }
    expected = {
        "id": case_id, "target_id": inp["target_id"],
        "author": next(m["who"] for m in inp["messages"] if m["id"] == inp["target_id"]),
        "evidence_ids": {m["id"] for m in inp["messages"] if m["id"] != inp["target_id"]},
    }
    return payload, expected


def read_sse(stream, cancel_event: threading.Event | None = None) -> tuple[str, dict]:
    """Read HTTP SSE until response.completed; reject incomplete/failed streams."""
    pieces: list[str] = []
    completed: dict | None = None
    data_lines: list[str] = []
    output_chars = 0
    received_bytes = 0
    received_lines = 0
    started = time.monotonic()
    def handle_event(lines: list[str]):
        nonlocal completed, output_chars
        if not lines:
            return
        raw = "\n".join(lines)
        if len(raw) > MAX_SSE_EVENT:
            raise SIWCError("SSE event is too large")
        if raw == "[DONE]":
            return
        try:
            event = json.loads(raw)
        except ValueError:
            raise SIWCError("Malformed SSE JSON")
        event_type = event.get("type")
        if event_type == "response.output_text.delta":
            delta = event.get("delta", "")
            if not isinstance(delta, str):
                raise SIWCError("Invalid text delta in SSE")
            output_chars += len(delta)
            if output_chars > MAX_OUTPUT:
                # Abort our response stream rather than silently spending more
                # plan budget on a runaway completion. The provider may already
                # have generated/billed tokens before transport closes.
                raise SIWCError("Response exceeds client-side output limit")
            pieces.append(delta)
        elif event_type == "response.completed":
            completed = event.get("response") or {}
            if completed.get("status") != "completed":
                raise SIWCError("Provider signaled completion with non-completed status")
        elif event_type in ("response.failed", "response.incomplete", "error"):
            err = event.get("response", {}).get("error") or event.get("error") or {}
            error_code = err.get("code", "unknown") if isinstance(err, dict) else "unknown"
            raise SIWCError(f"Response failed or incomplete: {str(error_code)[:100]}")
    for raw_line in stream:
        received_lines += 1
        received_bytes += len(raw_line)
        if (received_lines > MAX_SSE_LINES or received_bytes > MAX_SSE_BYTES
                or time.monotonic() - started > MAX_SSE_SECONDS):
            raise SIWCError("SSE exceeded local stream/heartbeat safety limits")
        if cancel_event is not None and cancel_event.is_set():
            raise SIWCError("Request cancelled locally; provider usage may already be incurred")
        if len(raw_line) > MAX_SSE_EVENT:
            raise SIWCError("SSE line is too large")
        try:
            line = raw_line.decode("utf-8-sig").rstrip("\r\n")
        except UnicodeDecodeError:
            raise SIWCError("Malformed UTF-8 in Responses SSE") from None
        if not line:
            handle_event(data_lines)
            data_lines.clear()
            if completed is not None:
                # The completed event is authoritative; do not keep an SSE
                # socket open indefinitely waiting for a transport EOF.
                break
        elif line.startswith("data:"):
            data_lines.append(line[5:].lstrip(" "))
    handle_event(data_lines)
    if completed is None:
        raise SIWCError("SSE stream ended without response.completed")
    text = "".join(pieces)
    if not text:
        for output in completed.get("output", []):
            for content in output.get("content", []):
                if content.get("type") == "output_text":
                    text += content.get("text", "")
                    if len(text) > MAX_OUTPUT:
                        raise SIWCError("Completed response exceeds client-side output limit")
    return text, completed


_SAFE_PROVIDER_CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
_SAFE_MEDIA_TYPE = re.compile(r"[a-z0-9][a-z0-9.+-]{0,49}/[a-z0-9][a-z0-9.+-]{0,49}\Z")
_SAFE_REQUEST_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}\Z")


def _unexpected_content_type(response, *, preview: bytes | None = None) -> None:
    """Fail closed; expose only validated protocol metadata, never raw bodies."""
    value = response.headers.get("Content-Type", "")
    mime = str(value).split(";", 1)[0].strip().lower()
    if not _SAFE_MEDIA_TYPE.fullmatch(mime):
        mime = "missing-or-invalid"
    status = getattr(response, "status", None)
    if type(status) is not int:
        getcode = getattr(response, "getcode", None)
        status = getcode() if callable(getcode) else None
    status_text = f"HTTP {status}" if type(status) is int and 100 <= status <= 599 else "HTTP status unknown"
    description = f"Responses returned {status_text}, Content-Type {mime}; expected text/event-stream"
    request_id = response.headers.get("x-request-id", "")
    if isinstance(request_id, str) and _SAFE_REQUEST_ID.fullmatch(request_id):
        description += "; request-id " + request_id
    parsed = None
    raw = b""
    if preview is not None:
        raw = preview
        if raw.lstrip().startswith((b"{", b"[")):
            description += "; body appears JSON"
        elif raw.lstrip().lower().startswith((b"<!doctype html", b"<html")):
            description += "; body appears HTML (possible VPN/proxy page)"
    elif mime == "application/json" or mime.endswith("+json"):
        reader = getattr(response, "read", None)
        if callable(reader):
            try:
                # Bound memory/time exposure and never print the raw response.
                raw = reader(8193)
            except (OSError, ValueError, UnicodeDecodeError, TypeError):
                raw = b""
    else:
        raw = b""
    if len(raw) <= 8192 and raw.lstrip().startswith((b"{", b"[")):
        try:
            parsed = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            pass
    if isinstance(parsed, dict):
        error = parsed.get("error")
        if isinstance(error, dict):
            for name in ("code", "type"):
                candidate = error.get(name)
                if isinstance(candidate, str) and _SAFE_PROVIDER_CODE.fullmatch(candidate):
                    description += f"; provider error {name}={candidate}"
                    break
            raise SIWCError(description + "; request rejected (no automatic retry)")
        if "detail" in parsed:
            raise SIWCError(description + "; provider admission detail present (redacted); no automatic retry")
        if parsed.get("status") == "completed" and isinstance(parsed.get("usage"), dict):
            raise UnknownResponseOutcome(
                description + "; completion not verified via SSE; possible plan usage (no automatic retry)",
                response_metadata={"usage": parsed["usage"]})
    raise UnknownResponseOutcome(description + "; plan usage outcome unknown (no automatic retry)")


def _http_error_metadata(error: urllib.error.HTTPError) -> str:
    """Return only non-secret HTTP troubleshooting identifiers."""
    diagnostics = []
    request_id = error.headers.get("x-request-id", "") if error.headers else ""
    if isinstance(request_id, str) and _SAFE_REQUEST_ID.fullmatch(request_id):
        diagnostics.append("request-id=" + request_id)
    try:
        raw = error.read(8193)
        body = json.loads(raw) if len(raw) <= 8192 else None
    except (OSError, ValueError, UnicodeDecodeError, TypeError):
        body = None
    finally:
        error.close()
    if isinstance(body, dict):
        problem = body.get("error")
        if isinstance(problem, dict):
            code = problem.get("code")
            if isinstance(code, str) and _SAFE_PROVIDER_CODE.fullmatch(code):
                diagnostics.append("provider-code=" + code)
            param = problem.get("param")
            if isinstance(param, str) and _SAFE_PROVIDER_CODE.fullmatch(param):
                diagnostics.append("param=" + param)
        elif "detail" in body:
            diagnostics.append("provider admission detail present (redacted)")
    return "; ".join(diagnostics)


def _inspect_missing_sse_header(response, cancel_event: threading.Event | None) -> tuple[str, dict]:
    """Some proxies remove/replace Content-Type; trust only recognizable SSE.

    MIME sniffing never changes the required request format. In particular,
    non-streamed JSON is NOT treated as a completed Responses stream.
    """
    try:
        source = iter(response)
    except TypeError:
        _unexpected_content_type(response)
    prefix: list[bytes] = []
    total = 0
    for _ in range(16):
        if cancel_event is not None and cancel_event.is_set():
            raise SIWCError("Request cancelled locally; provider usage may already be incurred")
        try:
            readline = getattr(response, "readline", None)
            line = readline(8193) if callable(readline) else next(source)
        except StopIteration:
            break
        if not line:
            break
        if not isinstance(line, bytes):
            raise UnknownResponseOutcome("Responses returned unexpected binary stream framing; outcome unknown")
        prefix.append(line)
        total += len(line)
        if total > 8192:
            raise UnknownResponseOutcome("Responses stream missing Content-Type and safe preview limit exceeded")
        stripped = line.lstrip(b"\xef\xbb\xbf \t\r\n")
        if stripped.startswith(b"data:"):
            try:
                candidate = json.loads(stripped[5:].strip())
            except (ValueError, UnicodeDecodeError):
                candidate = None
            if (isinstance(candidate, dict) and isinstance(candidate.get("type"), str)
                    and (candidate["type"].startswith("response.") or candidate["type"] == "error")):
                # Only a complete response.completed event makes this a success.
                return read_sse(itertools.chain(prefix, source), cancel_event)
        elif stripped.startswith((b"event:", b":", b"\n")) or not stripped:
            continue
        elif stripped.startswith((b"{", b"[", b"<")):
            break
        else:
            break
    # If the server returned a non-SSE body, inspect at most 8 KiB for
    # safe error *codes* and body shape. Never emit raw body or retry.
    if total < 8193:
        reader = getattr(response, "read", None)
        if callable(reader):
            try:
                extra = reader(8193 - total)
                if isinstance(extra, bytes):
                    prefix.append(extra)
            except (OSError, TimeoutError, ValueError):
                pass
    _unexpected_content_type(response, preview=b"".join(prefix))


def response_request(payload: dict, access_token: str,
                     cancel_event: threading.Event | None = None) -> tuple[str, dict]:
    if cancel_event is not None and cancel_event.is_set():
        raise SIWCError("Request cancelled before HTTP submission")
    if (payload.get("store") is not False or payload.get("stream") is not True
            or not isinstance(payload.get("input"), list)):
        raise SIWCError("Forbidden Responses payload: requires store:false, stream:true and input array")
    for unsupported in ("temperature", "max_output_tokens", "top_p", "background",
                        "previous_response_id", "metadata", "tools"):
        if unsupported in payload:
            raise SIWCError("Unsupported Responses field: " + unsupported)
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if len(data) > 24_000:
        raise SIWCError("Synthetic request exceeds the allowed transfer limit")
    req = urllib.request.Request(API_ROOT + "/responses", data=data, headers={
        "Authorization": "Bearer " + access_token,
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
    })
    try:
        with _open_request(req, timeout=125) as response:
            # Closing the response from another thread is best-effort. An
            # interrupted remote model may already have consumed plan usage.
            stop_watcher = threading.Event()
            def watcher():
                while not stop_watcher.wait(0.15):
                    if cancel_event is not None and cancel_event.is_set():
                        try:
                            response.close()
                        except OSError:
                            pass
                        break
            if cancel_event is not None:
                threading.Thread(target=watcher, daemon=True).start()
            try:
                mime = str(response.headers.get("Content-Type", "")).split(";", 1)[0].strip().lower()
                if mime != "text/event-stream":
                    return _inspect_missing_sse_header(response, cancel_event)
                return read_sse(response, cancel_event)
            finally:
                stop_watcher.set()
    except urllib.error.HTTPError as error:
        # Code is safe; never print raw response/request or credentials.
        status = error.code
        details = _http_error_metadata(error)
        suffix = "; " + details if details else ""
        if status == 429:
            raise SIWCError("ChatGPT plan/app limit reached. See https://chatgpt.com/settings/usage" + suffix) from None
        if status == 401:
            invalidate_access_token_if_current(access_token)
            raise SIWCError("ChatGPT HTTP 401: authorization identity rejected; sign in again" + suffix) from None
        if status == 403:
            # A region or plan policy refusal is not proof of revoked tokens.
            raise SIWCError("ChatGPT HTTP 403: access/policy/region restriction; session preserved" + suffix) from None
        raise SIWCError(f"Responses API rejected the request: HTTP {status}" + suffix) from None
    except (urllib.error.URLError, TimeoutError) as error:
        raise SIWCError(f"Responses network failure: {type(error).__name__}") from None
    except OSError:
        if cancel_event is not None and cancel_event.is_set():
            raise SIWCError("Request cancelled locally; remote usage may already be incurred") from None
        raise UnknownResponseOutcome("Network stream interrupted; request outcome unknown") from None
    except SIWCError as error:
        if str(error) == "SSE stream ended without response.completed":
            raise UnknownResponseOutcome(
                "SSE stream ended without response.completed; plan usage outcome unknown") from None
        raise


def validate_inference(raw: str, expected: dict) -> dict:
    sys.path.insert(0, str(PROJECT / "android-benchmark"))
    from holdout_eval import parse_response
    parsed, error = parse_response(raw)
    if error is not None:
        raise SIWCError("Invalid five-field v4 JSON: " + error)
    if parsed["target_message_id"] != expected["target_id"]:
        raise SIWCError("Model returned wrong target ID")
    if parsed["author"] != expected["author"]:
        raise SIWCError("Model returned wrong sender")
    if (set(parsed["evidence_ids"]) - expected["evidence_ids"]):
        raise SIWCError("Model returned evidence ID not in visible window")
    return parsed


def analyse(case_id: str, model: str, confirm: bool, no_paid_credits: bool = False,
            cancel_event: threading.Event | None = None):
    if not confirm:
        raise SIWCError("External request disabled: add --confirm-cloud for this synthetic case")
    if not no_paid_credits:
        raise SIWCError(
            "Check ChatGPT Settings → Usage and disable spending additional credits. "
            "Then confirm with --confirm-no-paid-credits."
        )
    if cancel_event is not None and cancel_event.is_set():
        raise SIWCError("Request cancelled before any cloud action")
    # Allow one active billable request across all Windows GUI and CLI processes.
    with process_lock(REQUEST_LOCK, timeout=0.3):
        payload, expected = build_synthetic_payload(case_id)
        available = {m["slug"] for m in discover_models()}
        if model not in available:
            raise SIWCError("Selected model is not in this account's model catalog")
        session = get_session_with_access()
        payload["model"] = model
        if cancel_event is not None and cancel_event.is_set():
            raise SIWCError("Request cancelled before inference")
        request_id = begin_attempt(case_id, model, session)
        print("Отправка 1 ВЫМЫШЛЕННОГО эпизода в OpenAI, модель:", model)
        try:
            text, completed = response_request(payload, session["access_token"], cancel_event)
        except UnknownResponseOutcome as exc:
            finish_attempt(request_id, "unknown", exc.response_metadata)
            raise
        except Exception:
            finish_attempt(request_id, "cancelled" if cancel_event is not None and
                           cancel_event.is_set() else "failed")
            raise
        # A returned completed SSE is counted as a completed cloud attempt
        # even when the model's semantic/JSON output then fails validation.
        finish_attempt(request_id, "completed", completed)
        parsed = validate_inference(text, expected)
        print(json.dumps({"scenario": case_id, "result": parsed}, ensure_ascii=False, indent=2))
        print("Статус Responses API:", completed.get("status"))
        usage = completed.get("usage")
        if isinstance(usage, dict):
            reported = {k: usage[k] for k in ("input_tokens", "output_tokens", "total_tokens")
                        if type(usage.get(k)) is int and usage[k] >= 0}
            print("API-reported tokens (not Plus quota):", reported or "not provided")
        else:
            print("API-reported tokens: not provided (no estimate)")
        print("JSON valid / ID and sender checked. Semantic correctness NOT guaranteed.")


def logout():
    with process_lock(REQUEST_LOCK, timeout=2.0):
        with process_lock(SESSION_LOCK):
            session = read_session()
            if not session:
                print("Already disconnected")
                return
            token = session.get("refresh_token")
            session.update(access_token=None, refresh_token=None, expires_at=0,
                           id_token=None, scopes=[], refresh_pending=False)
            # Local logout is immediate even when the server is unreachable.
            save_session(session)
    remote = False
    if token:
        try:
            config = http_json(DISCOVERY_URI)
            uri = config.get("revocation_endpoint", "")
            if uri.startswith(AUTH_ROOT + "/"):
                form = urllib.parse.urlencode({
                    "token": token, "token_type_hint": "refresh_token",
                    "client_id": session["client_id"],
                }).encode("utf-8")
                with _open_request(urllib.request.Request(
                    uri, data=form, headers={"Content-Type": "application/x-www-form-urlencoded"}
                ), timeout=20) as response:
                    remote = response.status == 200
        except (urllib.error.URLError, TimeoutError, ValueError, SIWCError):
            pass
    print("Local session disabled. Remote revocation:", "confirmed" if remote else "not confirmed")
    if not remote:
        print("You can also disconnect this app in ChatGPT Settings.")


def status():
    session = read_session()
    print("Storage: Windows DPAPI / LOCALAPPDATA; never saved in project.")
    print("Host configured:", STATE_FILE.exists())
    if not session:
        print("ChatGPT account: not signed in")
        return
    print("ChatGPT account:", session.get("email") or "(unidentified email)")
    print("Permission to use ChatGPT plan:", NEEDED_SCOPE <= set(session.get("scopes", [])))
    if not session.get("access_token"):
        token_status = "signed out / revoked"
    elif session.get("refresh_pending"):
        token_status = "refresh interrupted; browser reauthorization required"
    elif session.get("expires_at", 0) <= time.time():
        token_status = "expired (refresh required)"
    else:
        token_status = "stored and not yet expired (not proof of server acceptance)"
    print("Access-token status:", token_status)
    print("Manage app limits: https://chatgpt.com/settings/usage")


def local_statistics():
    counts = ledger_snapshot()
    print("Только локальные факты; это НЕ остаток лимита ChatGPT Plus.")
    print("Запросы:", counts["attempts"], "| завершено:", counts["completed"],
          "| ошибки:", counts["failed"], "| отменено:", counts["cancelled"],
          "| неизвестный исход (сбой/неожиданный ответ):", counts["in_progress"] + counts["unknown"])
    for token_field in ("input_tokens", "output_tokens", "total_tokens"):
        print(token_field + ":",
              counts[token_field] if counts[token_field + "_reports"] else "не возвращено API",
              f"(API reported in {counts[token_field+'_reports']} requests)")
    for entry in counts["last_entries"]:
        print(entry["at"], entry["case_id"], entry["model"], entry["status"])


def main(argv=None):
    parser = argparse.ArgumentParser(description="БРИИИЛИАНТ: Windows SIWC / synthetic-only test")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("login", help="Browser OAuth with explicit plan-usage consent")
    commands.add_parser("status", help="No network or token disclosure")
    commands.add_parser("models", help="List models available to the authorized account")
    commands.add_parser("logout", help="Revoke/clear credentials but preserve registration")
    commands.add_parser("usage", help="Show account usage settings")
    commands.add_parser("statistics", help="Show LOCAL attempts and API-reported tokens; never Plus quota")
    analyze = commands.add_parser("analyze", help="One synthetic v4 dialogue only, with explicit consent")
    analyze.add_argument("--case-id", required=True)
    analyze.add_argument("--model", required=True)
    analyze.add_argument("--confirm-cloud", action="store_true")
    analyze.add_argument("--confirm-no-paid-credits", action="store_true",
                         help="I checked ChatGPT Usage and disabled spending extra credits")
    args = parser.parse_args(argv)
    try:
        if args.action == "login":
            login()
        elif args.action == "status":
            status()
        elif args.action == "models":
            for m in discover_models():
                print(m["slug"], "-", m["name"])
        elif args.action == "analyze":
            analyse(args.case_id, args.model, args.confirm_cloud, args.confirm_no_paid_credits)
        elif args.action == "logout":
            logout()
        elif args.action == "usage":
            webbrowser.open("https://chatgpt.com/settings/usage")
        elif args.action == "statistics":
            local_statistics()
    except SIWCError as error:
        print("Ошибка:", error, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
