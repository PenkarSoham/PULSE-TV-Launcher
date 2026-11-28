# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Authentication for the HTTP API.

The TV page gets a local token. Phones pair with a short-lived PIN shown on the TV
and receive their own revocable token. Host headers are checked to stop DNS
rebinding, and CORS is limited to the packaged phone app.
"""
import hashlib
import hmac
import ipaddress
import secrets
import socket
import threading
import time

from .core import secrets_store

APP_ORIGINS = {"http://localhost", "https://localhost", "capacitor://localhost"}
PIN_TTL = 180
MAX_ATTEMPTS = 5

_lock = threading.Lock()
_pin = {"code": "", "expires": 0, "attempts": 0}


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def host_allowed(host_header):
    host = (host_header or "").strip().lower()
    if host.startswith("["):
        host = host[1:].split("]")[0]
    elif host.count(":") == 1:
        host = host.split(":")[0]
    name = socket.gethostname().lower()
    if host in ("localhost", name, f"{name}.local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    # Literal LAN or Tailscale-style addresses cannot be rebound.
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip in ipaddress.ip_network("100.64.0.0/10")


def is_loopback(addr):
    try:
        return ipaddress.ip_address(addr).is_loopback
    except ValueError:
        return False


def token_role(token, remote_addr):
    """Return 'local', 'remote' or None."""
    if not token:
        return None
    if is_loopback(remote_addr) and hmac.compare_digest(token.encode(), secrets_store.data["local_token"].encode()):
        return "local"
    if _digest(token) in secrets_store.data["devices"]:
        return "remote"
    return None


def start_pairing():
    with _lock:
        _pin.update(code=f"{secrets.randbelow(10**6):06d}", expires=time.time() + PIN_TTL, attempts=0)
        return _pin["code"], PIN_TTL


def stop_pairing():
    with _lock:
        _pin.update(code="", expires=0)


def pair(code, device_name):
    with _lock:
        if not _pin["code"] or time.time() > _pin["expires"]:
            return None, "No pairing code is active. Open 'Pair phone' on the TV."
        _pin["attempts"] += 1
        if not hmac.compare_digest(str(code).encode(), _pin["code"].encode()):
            if _pin["attempts"] >= MAX_ATTEMPTS:
                _pin.update(code="", expires=0)
                return None, "Too many wrong codes. Get a new code on the TV."
            return None, "Wrong code."
        _pin.update(code="", expires=0)
    token = secrets.token_urlsafe(32)
    entry = {"name": str(device_name or "Phone")[:40], "paired": int(time.time())}
    secrets_store.edit(lambda d: d["devices"].__setitem__(_digest(token), entry))
    return token, None


def devices():
    return [{"id": k[:12], **v} for k, v in secrets_store.get()["devices"].items()]


def revoke(device_id):
    def fn(data):
        for key in [k for k in data["devices"] if k.startswith(device_id)]:
            del data["devices"][key]
    if len(device_id) >= 12:
        secrets_store.edit(fn)
