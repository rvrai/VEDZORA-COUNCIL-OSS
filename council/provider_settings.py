"""Council v2 owner-local provider registry, text-only inference, fixed egress.

This is a trusted server-side API, not an authentication layer. The web caller
must enforce the existing owner boundary and public/synthetic data policy.
Keys are write-only through this API. Credentials use authenticated Fernet
cryptography and a separate POSIX owner-only wrapping key. This protects a
copied registry alone, not an attacker with access to both files or the owner
process. A local endpoint is an owner-trusted model server,
not proof of its own upstream privacy or billing behavior.

Official protocols: developers.openai.com/api/reference/resources/models/methods/list,
developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create,
api-docs.deepseek.com/api/list-models/, api-docs.deepseek.com/api/create-chat-completion/,
docs.ollama.com/api/tags, docs.ollama.com/api/chat,
platform.claude.com/docs/en/api/models/list, platform.claude.com/docs/en/api/messages/create,
www.alibabacloud.com/help/en/model-studio/base-url and /list-models.
Qwen uses the documented Virginia shared endpoint and matching region key.
"""
import contextlib
import http.client
import json
import os
from pathlib import Path
import re
import socket
import ssl
import stat
import tempfile
import threading
import time
from urllib.parse import urlsplit

class ProviderError(ValueError):
    """A deliberately sanitized user-visible provider error."""

ONLINE = {
    "openai": "https://api.openai.com/v1",
    "deepseek": "https://api.deepseek.com",
    "qwen": "https://dashscope-us.aliyuncs.com/compatible-mode/v1",
    "anthropic": "https://api.anthropic.com/v1",
}
BUILTIN_ID = "local-qwen"
BUILTIN_MODEL = "qwen3-1.7b-q4km"
ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}")
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}")
MAX_PROFILES, MAX_STATE, MAX_RESPONSE = 32, 262144, 2097152
MAX_MESSAGES, MAX_INPUT, MAX_OUTPUT, MAX_TOKENS = 32, 16384, 8192, 512
TIMEOUT = 45

def _id(value):
    if type(value) is not str or not ID.fullmatch(value):
        raise ProviderError("Invalid provider identifier")
    return value

def _model(value):
    if type(value) is not str or not MODEL.fullmatch(value) or ".." in value:
        raise ProviderError("Invalid model identifier")
    return value

def _local_url(value, kind):
    if type(value) is not str:
        raise ProviderError("Local provider requires a loopback HTTP URL")
    # Require a literal canonical host with explicit port. No credentials,
    # arbitrary paths, DNS or query/fragment processing.
    match = re.fullmatch(r"http://(127\.0\.0\.1|localhost|\[::1\]):([1-9][0-9]{0,4})(/?|/v1/?|/api/?)", value)
    if not match or int(match[2]) > 65535:
        raise ProviderError("Local provider requires a loopback HTTP URL and port")
    host, port, path = match.groups()
    if kind == "ollama" and path.rstrip("/") not in ("", "/api"):
        raise ProviderError("Invalid Ollama base path")
    if kind == "local-openai" and path.rstrip("/") not in ("", "/v1"):
        raise ProviderError("Invalid OpenAI-compatible base path")
    host = "127.0.0.1" if host == "localhost" else host
    return "http://" + host + ":" + port + ("/v1" if kind == "local-openai" else "")

def _key(value):
    if type(value) is not str or (value and (not 8 <= len(value) <= 1024 or not all(33 <= ord(c) <= 126 for c in value))):
        raise ProviderError("Invalid API key")
    return value

def _bytes(value):
    try:
        return len(value.encode("utf-8"))
    except UnicodeError:
        raise ProviderError("Invalid Unicode text") from None

def _label(value):
    if type(value) is not str or not value.strip() or _bytes(value) > 160 or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ProviderError("Invalid provider label")
    return value.strip()

def _profile(data, prior=None):
    if type(data) is not dict or set(data) - {"id","label","kind","base_url","enabled","api_key"}:
        raise ProviderError("Invalid provider profile")
    pid = _id(data.get("id"))
    kind = data.get("kind")
    if pid == BUILTIN_ID:
        raise ProviderError("Built-in provider cannot be modified")
    if type(kind) is not str or kind not in {*ONLINE, "ollama", "local-openai"}:
        raise ProviderError("Unsupported provider kind")
    if prior and kind != prior["kind"]:
        raise ProviderError("Provider kind is immutable; choose a new profile identifier")
    enabled = data.get("enabled")
    if type(enabled) is not bool:
        raise ProviderError("Explicit provider enabled flag required")
    if kind in ONLINE:
        if data.get("base_url") not in (None, "", ONLINE[kind]):
            raise ProviderError("Online provider endpoint is fixed")
        endpoint = ONLINE[kind]
    else:
        endpoint = _local_url(data.get("base_url"), kind)
    if "api_key" in data:
        key = _key(data["api_key"])
    else:
        key = prior["api_key"] if prior else ""
        if key and (kind != prior["kind"] or endpoint != prior["base_url"]):
            raise ProviderError("API key must be explicitly replaced or cleared when endpoint changes")
    if enabled and kind in ONLINE and not key:
        raise ProviderError("Enabled online provider requires an API key")
    return {"id":pid,"label":_label(data.get("label")),"kind":kind,"base_url":endpoint,"enabled":enabled,"api_key":key}

def _public(profile):
    return {key:profile[key] for key in ("id","label","kind","base_url","enabled")} | {"has_key":bool(profile["api_key"])}

def _secret_check(value, state):
    # Do not accidentally return registered keys through editable labels,
    # model names, or an upstream echo. No error contains the rejected string.
    if type(value) is str and any(p["api_key"] and p["api_key"] in value for p in state["profiles"]):
        raise ProviderError("Secret material is not accepted in provider metadata or text")

def _state_check(state):
    if type(state) is not dict or set(state) != {"profiles","default"} or type(state["profiles"]) is not list or len(state["profiles"]) > MAX_PROFILES:
        raise ProviderError("Invalid provider state")
    seen = set()
    for p in state["profiles"]:
        if _profile(p) != p or p["id"] in seen:
            raise ProviderError("Invalid provider state")
        seen.add(p["id"])
        for field in ("id","label","kind","base_url"):
            _secret_check(p[field], state)
    for name in (BUILTIN_ID, BUILTIN_MODEL, "Built-in Qwen", "builtin"):
        _secret_check(name, state)
    d = state["default"]
    if d is not None:
        if type(d) is not dict or set(d) != {"provider_id","model"}:
            raise ProviderError("Invalid saved provider default")
        _id(d["provider_id"])
        _model(d["model"])
        _secret_check(d["provider_id"], state)
        _secret_check(d["model"], state)
    return state

def _safe_regular(fd):
    s = os.fstat(fd)
    if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1 or s.st_uid != os.getuid() or stat.S_IMODE(s.st_mode) != 0o600:
        raise ProviderError("Provider state file must be owner-only")

def _transport(method, url, headers, payload, timeout, max_bytes):
    """No proxies, redirects, retries or external URLs accepted from callers."""
    parts = urlsplit(url)
    conn = None
    timer = None
    deadline = time.monotonic() + timeout
    try:
        if parts.scheme == "https":
            conn = http.client.HTTPSConnection(parts.hostname, parts.port or 443, timeout=timeout, context=ssl.create_default_context())
        else:
            conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=timeout)
        # Direct socket, TLS validation for online; watchdog enforces total I/O
        # deadline after connect even when a peer trickles response bytes.
        conn.connect()
        sock = conn.sock
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ProviderError("Provider request timed out")
        sock.settimeout(remaining)
        def cancel():
            try: sock.shutdown(socket.SHUT_RDWR)
            except OSError: pass
        timer = threading.Timer(remaining, cancel)
        timer.daemon = True
        timer.start()
        body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        target = parts.path + ("?" + parts.query if parts.query else "")
        conn.request(method, target, body=body, headers=headers)
        response = conn.getresponse()
        if response.status != 200:
            raise ProviderError("Provider request rejected (HTTP " + str(response.status) + ")")
        content_length = response.getheader("Content-Length")
        if content_length is not None and (not content_length.isdecimal() or int(content_length) > max_bytes):
            raise ProviderError("Provider response exceeds limit")
        if response.getheader("Content-Encoding", "identity").lower() != "identity":
            raise ProviderError("Provider response encoding unsupported")
        raw = response.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise ProviderError("Provider response exceeds limit")
        return json.loads(raw)
    except ProviderError:
        raise
    except Exception:
        raise ProviderError("Provider request failed") from None
    finally:
        if timer: timer.cancel()
        if conn: conn.close()

class ProviderStore:
    def __init__(self, state_dir, transport=None, builtin_complete=None):
        # POSIX mode checks intentionally fail closed on hosts where stdlib
        # cannot enforce owner-only ACLs. No fallback to permissive plaintext.
        if os.name != "posix" or not hasattr(os, "O_NOFOLLOW"):
            raise ProviderError("Owner-only provider storage requires POSIX permissions")
        self.root = Path(state_dir) / "provider-settings"
        self.root.parent.mkdir(parents=True, exist_ok=True)
        self.root.mkdir(mode=0o700, exist_ok=True)
        self.path = self.root / "registry.json"
        self.key_path = self.root / "credentials.key"
        self.transport = transport or _transport
        self.builtin_complete = builtin_complete
        self._lock = threading.RLock()
        self._check_dir()

    def _check_dir(self):
        try:
            st = self.root.lstat()
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o700:
                raise ProviderError("Provider state directory must be owner-only")
        except OSError:
            raise ProviderError("Provider state unavailable") from None

    @contextlib.contextmanager
    def _locked(self):
        import fcntl
        with self._lock:
            self._check_dir()
            fd = None
            try:
                fd = os.open(self.root / "registry.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
                _safe_regular(fd)
                fcntl.flock(fd, fcntl.LOCK_EX)
                yield
            except OSError:
                raise ProviderError("Provider state unavailable") from None
            finally:
                if fd is not None:
                    os.close(fd)

    def _cipher(self, create=False):
        try:
            from cryptography.fernet import Fernet
        except ImportError:
            raise ProviderError("Encrypted credentials require the cryptography package") from None
        fd = None
        try:
            try:
                fd = os.open(self.key_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            except FileNotFoundError:
                if not create:
                    raise ProviderError("Provider credential wrapping key unavailable")
                # Called only while process and file locks are held; atomic exclusive
                # creation prevents accidental overwrite of an existing wrapping key.
                fd = os.open(self.key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                key = Fernet.generate_key()
                _safe_regular(fd)
                with os.fdopen(fd,"wb") as stream:
                    fd = None
                    stream.write(key)
                    stream.flush()
                    os.fsync(stream.fileno())
                return Fernet(key)
            _safe_regular(fd)
            with os.fdopen(fd,"rb") as stream:
                fd = None
                key = stream.read(128)
            return Fernet(key)
        except ProviderError:
            raise
        except Exception:
            raise ProviderError("Provider credential wrapping key unavailable or invalid") from None
        finally:
            if fd is not None: os.close(fd)

    def _decode_state(self, stored):
        if type(stored) is not dict or set(stored) != {"profiles","default"} or type(stored["profiles"]) is not list:
            raise ProviderError("Invalid provider state")
        profiles = []
        for record in stored["profiles"]:
            if type(record) is not dict or set(record) != {"id","label","kind","base_url","enabled","credential"}:
                raise ProviderError("Invalid encrypted provider state")
            token = record["credential"]
            if type(token) is not str:
                raise ProviderError("Invalid encrypted provider state")
            p = {k:v for k,v in record.items() if k != "credential"}
            if token:
                try:
                    decoded = json.loads(self._cipher().decrypt(token.encode("ascii")))
                    if type(decoded) is not dict or set(decoded) != {"id","kind","base_url","api_key"} or any(decoded[k] != p[k] for k in ("id","kind","base_url")):
                        raise ProviderError("Provider credential binding mismatch")
                    p["api_key"] = decoded["api_key"]
                except Exception:
                    raise ProviderError("Provider credential cannot be decrypted") from None
            else:
                p["api_key"] = ""
            profiles.append(p)
        return _state_check({"profiles":profiles,"default":stored["default"]})

    def _encode_state(self, state):
        _state_check(state)
        profiles = []
        for p in state["profiles"]:
            record = {k:v for k,v in p.items() if k != "api_key"}
            if p["api_key"]:
                envelope = json.dumps({k:p[k] for k in ("id","kind","base_url","api_key")},separators=(",",":")).encode()
                record["credential"] = self._cipher(create=True).encrypt(envelope).decode("ascii")
            else:
                record["credential"] = ""
            profiles.append(record)
        return {"profiles":profiles,"default":state["default"]}

    def _read(self):
        fd = None
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            _safe_regular(fd)
            with os.fdopen(fd, "rb") as stream:
                fd = None
                raw = stream.read(MAX_STATE + 1)
            if len(raw) > MAX_STATE:
                raise ProviderError("Provider state exceeds limit")
            return self._decode_state(json.loads(raw))
        except FileNotFoundError:
            return {"profiles": [], "default": None}
        except ProviderError:
            raise
        except Exception:
            raise ProviderError("Invalid provider state") from None
        finally:
            if fd is not None:
                os.close(fd)

    def _write(self, state):
        data = json.dumps(self._encode_state(state), ensure_ascii=False, separators=(",",":")).encode()
        if len(data) > MAX_STATE:
            raise ProviderError("Provider state exceeds limit")
        fd, temp = tempfile.mkstemp(prefix=".registry-", dir=self.root)
        try:
            with os.fdopen(fd, "wb") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, self.path)
        finally:
            if os.path.exists(temp): os.unlink(temp)

    def _builtin(self):
        return {"id":BUILTIN_ID,"label":"Built-in Qwen","kind":"builtin","base_url":"","enabled":callable(self.builtin_complete),"api_key":""}

    def _get(self, pid, state):
        _id(pid)
        if pid == BUILTIN_ID:
            p = self._builtin()
        else:
            p = next((p for p in state["profiles"] if p["id"] == pid), None)
        if not p or not p["enabled"]:
            raise ProviderError("Provider unavailable or disabled")
        return p

    def list_profiles(self):
        with self._locked():
            state = self._read()
            return {"profiles":[_public(self._builtin())] + [_public(p) for p in state["profiles"]], "default":state["default"]}

    def save_provider(self, profile_dict):
        with self._locked():
            state = self._read()
            if type(profile_dict) is not dict:
                raise ProviderError("Invalid provider profile")
            pid = _id(profile_dict.get("id"))
            old = next((p for p in state["profiles"] if p["id"] == pid), None)
            new = _profile(profile_dict, old)
            state["profiles"] = [p for p in state["profiles"] if p["id"] != pid] + [new]
            self._write(state)
            return _public(new)

    def _resolve(self, selection, state):
        if selection is None:
            selection = state["default"]
        if type(selection) is not dict or set(selection) != {"provider_id","model"}:
            raise ProviderError("Select an available provider and model")
        pid, model = _id(selection["provider_id"]), _model(selection["model"])
        p = self._get(pid, state)
        _secret_check(model, state)
        if pid == BUILTIN_ID and model != BUILTIN_MODEL:
            raise ProviderError("Unsupported built-in model")
        if p["kind"] == "ollama" and re.search(r"(?:[-:]cloud)(?:$|[:/.-])", model, re.I):
            raise ProviderError("Ollama cloud models are not allowed in a local profile")
        return {"provider_id":pid,"model":model}

    def resolve(self, selection_or_none):
        with self._locked():
            return self._resolve(selection_or_none, self._read())

    def set_default(self, provider_id, model):
        with self._locked():
            state = self._read()
            state["default"] = self._resolve({"provider_id":provider_id,"model":model}, state)
            self._write(state)
            return state["default"]

    def _headers(self, p):
        headers = {"Accept":"application/json","Content-Type":"application/json","Accept-Encoding":"identity"}
        if p["kind"] == "anthropic":
            headers.update({"x-api-key":p["api_key"],"anthropic-version":"2023-06-01"})
        elif p["api_key"]:
            headers["Authorization"] = "Bearer " + p["api_key"]
        return headers

    def _request(self, p, method, url, payload=None):
        # Even injected transports may not echo exception detail into UI/logs.
        try:
            response = self.transport(method, url, self._headers(p), payload, TIMEOUT, MAX_RESPONSE)
            if type(response) is not dict or len(json.dumps(response, ensure_ascii=False).encode()) > MAX_RESPONSE:
                raise ProviderError("Invalid provider response")
            return response
        except Exception:
            raise ProviderError("Provider request failed or response invalid") from None

    def discover(self, provider_id):
        with self._locked():
            state = self._read()
            p = self._get(provider_id, state)
        kind, base = p["kind"], p["base_url"]
        if kind == "builtin":
            return [BUILTIN_MODEL]
        if kind == "ollama":
            response = self._request(p,"GET",base+"/api/tags")
            records, field = response.get("models"), "name"
        elif kind == "qwen":
            response = self._request(p,"GET","https://dashscope-us.aliyuncs.com/api/v1/models?providers=qwen&capabilities=TG&page_no=1&page_size=100")
            output = response.get("output")
            records, field = output.get("models") if isinstance(output,dict) and response.get("success") is True else None, "model"
        else:
            response = self._request(p,"GET",base+"/models")
            records, field = response.get("data"), "id"
        if type(records) is not list or len(records) > 10000:
            raise ProviderError("Invalid provider model catalog")
        models = []
        for record in records:
            if type(record) is not dict:
                raise ProviderError("Invalid provider model catalog")
            if kind == "ollama" and (record.get("remote_host") or record.get("remote_model")):
                continue
            model = _model(record.get(field))
            _secret_check(model,state)
            if kind == "ollama" and re.search(r"(?:[-:]cloud)(?:$|[:/.-])",model,re.I):
                continue
            if model not in models:
                models.append(model)
        return models[:1000]

    def complete(self, provider_id, model, messages):
        with self._locked():
            state = self._read()
            self._resolve({"provider_id":provider_id,"model":model},state)
            p = self._get(provider_id,state)
        if type(messages) is not list or not 1 <= len(messages) <= MAX_MESSAGES:
            raise ProviderError("Invalid message count")
        clean = []
        length = 0
        for message in messages:
            if (type(message) is not dict or set(message) != {"role","content"}
                or message["role"] not in ("system","user","assistant")
                or type(message["content"]) is not str or not message["content"].strip()):
                raise ProviderError("Only text system, user and assistant messages are accepted")
            content = message["content"]
            _secret_check(content,state)
            length += _bytes(content)
            if length > MAX_INPUT:
                raise ProviderError("Provider input exceeds limit")
            clean.append({"role":message["role"],"content":content})
        if not any(m["role"]=="user" for m in clean):
            raise ProviderError("At least one user message required")
        kind, base = p["kind"],p["base_url"]
        if kind == "builtin":
            try: text = self.builtin_complete(model,clean)
            except Exception: raise ProviderError("Built-in provider request failed") from None
        elif kind == "anthropic":
            system = []
            conversation = []
            for m in clean:
                if m["role"]=="system":
                    if conversation: raise ProviderError("Claude system messages must precede conversation")
                    system.append(m["content"])
                else: conversation.append(m)
            body = {"model":model,"messages":conversation,"max_tokens":MAX_TOKENS,"stream":False}
            if system: body["system"]="\n".join(system)
            result = self._request(p,"POST",base+"/messages",body)
            blocks = result.get("content")
            if type(blocks) is not list or any(type(b) is not dict or b.get("type") != "text" or type(b.get("text")) is not str for b in blocks):
                raise ProviderError("Provider returned non-text content")
            if result.get("stop_reason") in ("tool_use","pause_turn"):
                raise ProviderError("Provider requested unsupported tools")
            text = "\n".join(b["text"] for b in blocks)
        else:
            body = {"model":model,"messages":clean,"stream":False}
            if kind == "ollama":
                body["options"] = {"num_predict":MAX_TOKENS}
                result = self._request(p,"POST",base+"/api/chat",body)
                msg = result.get("message")
                if result.get("done") is not True:
                    raise ProviderError("Provider response incomplete")
            else:
                body["max_completion_tokens" if kind == "openai" else "max_tokens"] = MAX_TOKENS
                if kind == "openai": body["store"]=False
                result = self._request(p,"POST",base+"/chat/completions",body)
                choices = result.get("choices")
                if type(choices) is not list or len(choices) != 1 or type(choices[0]) is not dict:
                    raise ProviderError("Invalid chat completion response")
                if choices[0].get("finish_reason") in ("tool_calls","function_call"):
                    raise ProviderError("Provider requested unsupported tools")
                msg = choices[0].get("message")
            if type(msg) is not dict or msg.get("tool_calls") or msg.get("function_call"):
                raise ProviderError("Provider returned unsupported response")
            text = msg.get("content")
        if type(text) is not str or not text.strip() or _bytes(text) > MAX_OUTPUT:
            raise ProviderError("Invalid or oversized provider text")
        _secret_check(text,state)
        return text
