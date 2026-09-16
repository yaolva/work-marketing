"""Stage 2 echo bridge: receive a card snapshot, echo it back tagged as echo.

SAFE BY DESIGN: this server is read-only towards Bitrix. It never writes
to Bitrix, never shells out anywhere. A dead bridge or a timeout
cannot corrupt a card: all field writes (later stages) happen client-side
in the userscript and are confirm-gated there. The echo test only proves
the WSL<->browser socket path works. Accepted snapshots ARE dropped as
JSON envelopes into the pipeline relay dir (Stage 4 file-drop relay);
that relay write is best-effort and never breaks the echo.

Protocol (first message on every connection must be JSON):
    {"type": "snapshot", "token": "<shared secret>", "payload": {...}}

Replies:
    valid snapshot -> {"type": "echo", "received_at": "<ISO-8601 UTC>",
                       "request_id": "<card_id>-<sha1[:12]>",
                       "payload": <same object>}
    any violation  -> {"type": "error", "code": "<bad_token|bad_origin|"
                       "bad_message>", "message": "..."} then close(1008).

Stage 4 relay: every accepted snapshot is ALSO dropped as a JSON envelope
into the pipeline relay dir (PIPELINE_REQUEST_DIR, default
/app/knowledge/pipeline/requests) for the host-side executor. The relay
write is best-effort and never breaks the echo. request_id is stable per
snapshot content, so re-sends are idempotent downstream.

Gates: Origin header must be in the allowlist (or absent when
allow_missing_origin is true); token must match BRIDGE_TOKEN exactly
(compare_digest). Oversized frames are rejected by max_size (close 1009).

Configuration (configurable-by-nature values come from env / config file,
never hardcoded mid-code):
    BRIDGE_PORT (default 8765), BRIDGE_TOKEN (required, fail-closed),
    BRIDGE_SEND_TIMEOUT (default 10.0 s),
    BRIDGE_MAX_MESSAGE_BYTES (default 2000000),
    BRIDGE_CONFIG (default /app/local.config.json).
local.config.json shape: {"allowed_origins": ["https://..."],
"allow_missing_origin": true}. See local.config.json.example.
"""

import asyncio
import hashlib
import hmac
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from websockets.asyncio.server import serve

DEFAULT_PORT = 8765
DEFAULT_SEND_TIMEOUT = 10.0
DEFAULT_MAX_MESSAGE_BYTES = 2000000
DEFAULT_CONFIG_PATH = "/app/local.config.json"
# Stage 4 pipeline relay: snapshots accepted over WS are also dropped here
# as JSON envelopes for the host-side executor (bind-mounted knowledge/).
DEFAULT_RELAY_DIR = "/app/knowledge/pipeline/requests"

# Explicit protocol error messages (clients key off "code").
ERR_BAD_TOKEN = ("bad_token", "unknown or missing token")
ERR_BAD_ORIGIN = ("bad_origin", "origin not in allowlist")
ERR_BAD_MESSAGE = ("bad_message", "first message must be JSON "
                   '{"type":"snapshot","token":...,"payload":...}')


@dataclass
class BridgeConfig:
    port: int = DEFAULT_PORT
    token: str = ""
    send_timeout: float = DEFAULT_SEND_TIMEOUT
    max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES
    allowed_origins: list = field(default_factory=list)
    allow_missing_origin: bool = True
    relay_dir: str = DEFAULT_RELAY_DIR


def load_allowed_origins(config_path):
    """Read Origin allowlist from JSON config; tolerate absence gracefully.

    Missing/unreadable file -> default that accepts only Origin-less
    clients (python test clients, curl) and rejects every browser Origin.
    The owner adds the admin page origin after the first probe.
    """
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return [], True
    origins = data.get("allowed_origins", [])
    if not isinstance(origins, list):
        origins = []
    allow_missing = data.get("allow_missing_origin", True)
    return [str(o) for o in origins], bool(allow_missing)


def load_config_from_env():
    """Build config from env; raise RuntimeError when fail-closed (no token)."""
    token = os.environ.get("BRIDGE_TOKEN", "")
    if not token:
        raise RuntimeError("BRIDGE_TOKEN is empty: refusing to start "
                           "without a shared secret (fail-closed).")
    config_path = os.environ.get("BRIDGE_CONFIG", DEFAULT_CONFIG_PATH)
    origins, allow_missing = load_allowed_origins(config_path)
    return BridgeConfig(
        port=int(os.environ.get("BRIDGE_PORT", str(DEFAULT_PORT))),
        token=token,
        send_timeout=float(os.environ.get("BRIDGE_SEND_TIMEOUT",
                                          str(DEFAULT_SEND_TIMEOUT))),
        max_message_bytes=int(os.environ.get("BRIDGE_MAX_MESSAGE_BYTES",
                                             str(DEFAULT_MAX_MESSAGE_BYTES))),
        allowed_origins=origins,
        allow_missing_origin=allow_missing,
        relay_dir=os.environ.get("PIPELINE_REQUEST_DIR", DEFAULT_RELAY_DIR),
    )


def check_origin(origin, config):
    """True when the Origin header passes the allowlist."""
    if not origin:
        return config.allow_missing_origin
    return origin in config.allowed_origins


def check_token(token, config):
    """Constant-time comparison against the shared secret."""
    if not isinstance(token, str) or not token:
        return False
    return hmac.compare_digest(token, config.token)


def utcnow_iso():
    return datetime.now(timezone.utc).isoformat()


def compute_request_id(payload):
    """Stable request id: <card_id>-<sha1(canon payload)[:12]>.

    Idempotency key for the pipeline relay: re-sending the same snapshot
    yields the same file name, so the host executor never double-processes
    it (it skips request ids already marked done).
    """
    card_id = None
    if isinstance(payload, dict):
        card_id = payload.get("card_id")
    try:
        canon = json.dumps(payload, sort_keys=True, ensure_ascii=False,
                           default=str)
    except Exception:
        canon = str(payload)
    digest = hashlib.sha1(canon.encode("utf-8")).hexdigest()[:12]
    safe_card = re.sub(r"[^A-Za-z0-9_-]+", "_", str(card_id)) if card_id else "nocard"
    return "%s-%s" % (safe_card, digest)


def write_relay_file(relay_dir, request_id, payload, received_at):
    """Drop the snapshot envelope into the relay dir (best-effort).

    Returns the file path on success, None on any OSError: a failed relay
    write must never break the echo roundtrip (Stage-2 compat).
    """
    envelope = {"request_id": request_id, "received_at": received_at,
                "payload": payload}
    try:
        os.makedirs(relay_dir, exist_ok=True)
        path = os.path.join(relay_dir, request_id + ".json")
        tmp_path = path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(envelope, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
        return path
    except OSError as exc:
        print("relay write failed request_id=%s dir=%r %r"
              % (request_id, relay_dir, exc), flush=True)
        return None


def peer_label(websocket):
    try:
        addr = websocket.remote_address
        # NOTE: behind Docker this is the docker gateway IP, not the real
        # client host. Expected. Origin+token are the real gates.
        return "%s:%s" % (addr[0], addr[1]) if addr else "unknown"
    except Exception:
        return "unknown"


async def send_json(websocket, obj, config):
    data = json.dumps(obj)
    await asyncio.wait_for(websocket.send(data),
                           timeout=config.send_timeout)


async def reject(websocket, code, message, config):
    try:
        await send_json(websocket, {"type": "error", "code": code,
                                    "message": message}, config)
    except Exception:
        pass
    await websocket.close(code=1008, reason="%s: %s" % (code, message))


async def handle_connection(websocket, config):
    peer = peer_label(websocket)
    try:
        origin = websocket.request.headers.get("Origin")
    except Exception:
        origin = None
    if not check_origin(origin, config):
        print("reject peer=%s origin=%r reason=bad_origin" % (peer, origin),
              flush=True)
        await reject(websocket, *ERR_BAD_ORIGIN, config)
        return
    try:
        raw = await asyncio.wait_for(websocket.recv(),
                                     timeout=config.send_timeout)
    except asyncio.TimeoutError:
        print("reject peer=%s reason=recv_timeout" % peer, flush=True)
        await reject(websocket, *ERR_BAD_MESSAGE, config)
        return
    except Exception as exc:
        # Oversized frame (1009) or broken pipe: just log, nothing to send.
        print("reject peer=%s reason=recv_error %r" % (peer, exc), flush=True)
        return
    if not isinstance(raw, str):
        await reject(websocket, *ERR_BAD_MESSAGE, config)
        return
    try:
        msg = json.loads(raw)
    except json.JSONDecodeError:
        print("reject peer=%s reason=not_json bytes=%d" % (peer, len(raw)),
              flush=True)
        await reject(websocket, *ERR_BAD_MESSAGE, config)
        return
    if (not isinstance(msg, dict) or msg.get("type") != "snapshot"
            or "payload" not in msg):
        print("reject peer=%s reason=bad_shape bytes=%d"
              % (peer, len(raw)), flush=True)
        await reject(websocket, *ERR_BAD_MESSAGE, config)
        return
    if not check_token(msg.get("token"), config):
        print("reject peer=%s reason=bad_token bytes=%d"
              % (peer, len(raw)), flush=True)
        await reject(websocket, *ERR_BAD_TOKEN, config)
        return
    payload = msg["payload"]
    # Stage 4: relay a copy for the host-side pipeline executor, then echo
    # exactly as before (plus an additive request_id; Stage-2 clients that
    # only read type/payload keep working).
    received_at = utcnow_iso()
    request_id = compute_request_id(payload)
    relay_path = write_relay_file(config.relay_dir, request_id, payload,
                                  received_at)
    reply = {"type": "echo", "received_at": received_at,
             "request_id": request_id, "payload": payload}
    try:
        await send_json(websocket, reply, config)
    except Exception as exc:
        print("peer=%s send_failed %r" % (peer, exc), flush=True)
        return
    try:
        payload_size = len(json.dumps(payload))
    except Exception:
        payload_size = -1
    print("echo peer=%s origin=%r in_bytes=%d payload_bytes=%d "
          "request_id=%s relay=%s"
          % (peer, origin, len(raw), payload_size, request_id, relay_path),
          flush=True)


async def run_server(config, stop_event=None):
    """Serve forever (or until stop_event is set, used by tests)."""
    async def handler(websocket):
        await handle_connection(websocket, config)

    # Always bind 0.0.0.0 INSIDE the container; the 127.0.0.1-vs-0.0.0.0
    # choice lives in the compose `ports:` publish spec (Decision #5).
    async with serve(handler, "0.0.0.0", config.port,
                     max_size=config.max_message_bytes) as server:
        print("bridge listening on 0.0.0.0:%d "
              "(publish via compose ports:)" % config.port, flush=True)
        if stop_event is None:
            await server.serve_forever()
        else:
            await stop_event.wait()


def main():
    config = load_config_from_env()
    asyncio.run(run_server(config))


if __name__ == "__main__":
    main()
