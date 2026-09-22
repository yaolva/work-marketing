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
    {"type": "fill_plan_request", "token": "<shared secret>",
     "card_id": "<card id>"}
    {"type": "apply_result", "token": "<shared secret>", "payload": {
        "card_id": "<card id>", "category": "<slug>",
        "approved": ["<field_id>", ...],
        "rejected": ["<field_id>", ...],
        "user_corrections": [{"field_id": ..., "proposed": ...,
                              "final": ...}, ...]}}

Replies:
    valid snapshot -> {"type": "echo", "received_at": "<ISO-8601 UTC>",
                       "request_id": "<card_id>-<sha1[:12]>",
                       "payload": <same object>}
    fill_plan_request, plan stored ->
        {"type": "fill_plan", "card_id": ..., "request_id": ...,
         "category": ..., "produced_at": ...,
         "fill_plan": {"items": [...]}, "stripped_locked": [...],
         "received_at": "<ISO-8601 UTC>"}
        Locked field_ids are re-stripped server-side (defense in depth:
        the pipeline validator already strips them) and listed under
        stripped_locked; they never appear in fill_plan.items.
    fill_plan_request, nothing stored ->
        {"type": "error", "code": "not_found", ...}
    valid apply_result ->
        {"type": "apply_result_ack", "card_id": ..., "category": ...,
         "written": <jsonl lines appended>, "path": "<file name>",
         "received_at": "<ISO-8601 UTC>"}
        One jsonl line per field event ({timestamp, card_id, field_id,
        event: approved|rejected|corrected, proposed, final}) is appended
        to <corrections_dir>/<category>.jsonl.
    any violation  -> {"type": "error", "code": "<bad_token|bad_origin|"
                       "bad_message|not_found|write_failed>",
                       "message": "..."} then close(1008).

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
    PIPELINE_REQUEST_DIR (relay drop dir, Stage 4),
    PIPELINE_RESULT_DIR (fill_plan store, Stage 5 serve path),
    CORRECTIONS_DIR (apply_result jsonl store, Stage 5).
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

try:
    from validator import is_locked
except ImportError:  # allow running from repo root as `python bridge/..`
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from validator import is_locked

try:
    from brand_dict import BRAND_DICT_FILENAME, harvest_payload
except ImportError:  # same fallback as above
    import sys as _sys2
    _sys2.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from brand_dict import BRAND_DICT_FILENAME, harvest_payload

DEFAULT_PORT = 8765
DEFAULT_SEND_TIMEOUT = 10.0
DEFAULT_MAX_MESSAGE_BYTES = 2000000
DEFAULT_CONFIG_PATH = "/app/local.config.json"
# Stage 4 pipeline relay: snapshots accepted over WS are also dropped here
# as JSON envelopes for the host-side executor (bind-mounted knowledge/).
DEFAULT_RELAY_DIR = "/app/knowledge/pipeline/requests"
# Stage 5: validated fill_plans are served from here
# (<card_id>-<sha1>.json written by the host-side executor), and
# per-field apply feedback lands in <corrections_dir>/<category>.jsonl.
DEFAULT_RESULTS_DIR = "/app/knowledge/pipeline/results"
DEFAULT_CORRECTIONS_DIR = "/app/knowledge/corrections"

# Explicit protocol error messages (clients key off "code").
ERR_BAD_TOKEN = ("bad_token", "unknown or missing token")
ERR_BAD_ORIGIN = ("bad_origin", "origin not in allowlist")
ERR_BAD_MESSAGE = ("bad_message", "first message must be one of "
                   '{"type":"snapshot",...}, {"type":"fill_plan_request",'
                   '"card_id":...}, {"type":"apply_result","payload":{...}}')
ERR_NOT_FOUND = ("not_found", "no fill_plan stored for this card_id")
ERR_WRITE_FAILED = ("write_failed", "could not record the apply_result")


@dataclass
class BridgeConfig:
    port: int = DEFAULT_PORT
    token: str = ""
    send_timeout: float = DEFAULT_SEND_TIMEOUT
    max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES
    allowed_origins: list = field(default_factory=list)
    allow_missing_origin: bool = True
    relay_dir: str = DEFAULT_RELAY_DIR
    results_dir: str = DEFAULT_RESULTS_DIR
    corrections_dir: str = DEFAULT_CORRECTIONS_DIR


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
        results_dir=os.environ.get("PIPELINE_RESULT_DIR",
                                   DEFAULT_RESULTS_DIR),
        corrections_dir=os.environ.get("CORRECTIONS_DIR",
                                       DEFAULT_CORRECTIONS_DIR),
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


# ---- Stage 5: fill_plan serving + apply_result capture ----

def safe_name(text, fallback="uncategorized"):
    """Filesystem-safe token for card ids / category slugs."""
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", str(text or "")).strip("_")
    return cleaned or fallback


def find_result_file(results_dir, card_id):
    """Newest <card_id>-*.json result file, or None.

    Never raises: a missing/unreadable dir simply means "no plan".
    The trailing dash in the prefix keeps card "33" from matching
    card "331000" files.
    """
    safe = safe_name(card_id, fallback="")
    if not safe:
        return None
    try:
        names = os.listdir(results_dir)
    except OSError:
        return None
    prefix = safe + "-"
    best, best_mtime = None, -1.0
    for name in names:
        if not (name.startswith(prefix) and name.endswith(".json")):
            continue
        path = os.path.join(results_dir, name)
        try:
            if not os.path.isfile(path):
                continue
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        if mtime > best_mtime:
            best, best_mtime = path, mtime
    return best


def load_fill_plan(results_dir, card_id):
    """Return (envelope_dict, None) or (None, reason_string)."""
    path = find_result_file(results_dir, card_id)
    if path is None:
        return None, ("no fill_plan stored for card_id %r "
                      "(run the pipeline for this card first)" % (card_id,))
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as exc:
        return None, "stored fill_plan unreadable: %s" % (exc,)
    if not isinstance(data, dict):
        return None, "stored fill_plan has a bad shape"
    return data, None


def strip_locked_items(items):
    """Split plan items into (writable, stripped_locked_ids).

    Defense in depth: the pipeline validator already strips locked fields
    before writing result files, but the serve path re-checks so a locked
    field can never reach a writable plan reply, even if a result file
    was produced by an older pipeline version.
    """
    kept, stripped = [], []
    for item in items:
        if not isinstance(item, dict):
            continue
        field_id = item.get("field_id")
        if (isinstance(field_id, str)
                and is_locked(field_id, item.get("label", ""))):
            stripped.append(field_id)
            continue
        kept.append(item)
    return kept, stripped


def build_apply_lines(card_id, payload, stamp):
    """Normalize an apply_result payload to jsonl-ready line dicts.

    Raises ValueError on a bad shape (caller replies bad_message).
    Line shape: {timestamp, card_id, field_id, event,
                 proposed, final}; event is one of
    approved | rejected | corrected.
    """
    if not isinstance(payload, dict):
        raise ValueError("apply_result payload must be an object")
    if not isinstance(card_id, str) or not card_id.strip():
        raise ValueError("apply_result needs a card_id string")
    card_id = card_id.strip()
    lines = []

    def check_ids(values, what):
        if not isinstance(values, list):
            raise ValueError("%s must be a list" % what)
        for entry in values:
            if not isinstance(entry, str) or not entry.strip():
                raise ValueError("%s must hold field_id strings" % what)
        return [entry.strip() for entry in values]

    for field_id in check_ids(payload.get("approved", []), "approved"):
        lines.append({"timestamp": stamp, "card_id": card_id,
                      "field_id": field_id, "event": "approved",
                      "proposed": None, "final": None})
    for field_id in check_ids(payload.get("rejected", []), "rejected"):
        lines.append({"timestamp": stamp, "card_id": card_id,
                      "field_id": field_id, "event": "rejected",
                      "proposed": None, "final": None})
    corrections = payload.get("user_corrections", [])
    if not isinstance(corrections, list):
        raise ValueError("user_corrections must be a list")
    for entry in corrections:
        if (not isinstance(entry, dict)
                or not isinstance(entry.get("field_id"), str)
                or not entry["field_id"].strip()):
            raise ValueError("each user_correction needs a field_id string")
        lines.append({"timestamp": stamp, "card_id": card_id,
                      "field_id": entry["field_id"].strip(),
                      "event": "corrected",
                      "proposed": entry.get("proposed"),
                      "final": entry.get("final")})
    return lines


def append_correction_lines(corrections_dir, category, lines):
    """Append line dicts to <corrections_dir>/<category>.jsonl.

    Returns the file name. Raises OSError when the dir/file is unusable
    (caller replies write_failed so the userscript can retry).
    """
    os.makedirs(corrections_dir, exist_ok=True)
    name = safe_name(category) + ".jsonl"
    path = os.path.join(corrections_dir, name)
    with open(path, "a", encoding="utf-8") as f:
        for line in lines:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
        f.flush()
    return name


async def handle_fill_plan_request(websocket, msg, config, peer):
    card_id = msg.get("card_id")
    if not isinstance(card_id, str) or not card_id.strip():
        await reject(websocket, *ERR_BAD_MESSAGE, config)
        return
    card_id = card_id.strip()
    doc, error = load_fill_plan(config.results_dir, card_id)
    if doc is None:
        print("fill_plan peer=%s card_id=%r miss (%s)"
              % (peer, card_id, error), flush=True)
        await reject(websocket, *ERR_NOT_FOUND, config)
        return
    plan = doc.get("fill_plan")
    raw_items = plan.get("items") if isinstance(plan, dict) else None
    if not isinstance(raw_items, list):
        raw_items = []
    items, stripped = strip_locked_items(raw_items)
    reply = {"type": "fill_plan", "card_id": card_id,
             "request_id": doc.get("request_id"),
             "category": doc.get("category"),
             "produced_at": doc.get("produced_at"),
             "fill_plan": {"items": items},
             "stripped_locked": stripped,
             "received_at": utcnow_iso()}
    try:
        await send_json(websocket, reply, config)
    except Exception as exc:
        print("peer=%s send_failed %r" % (peer, exc), flush=True)
        return
    print("fill_plan peer=%s card_id=%r request_id=%s items=%d "
          "stripped_locked=%s"
          % (peer, card_id, doc.get("request_id"), len(items), stripped),
          flush=True)


async def handle_apply_result(websocket, msg, config, peer):
    payload = msg.get("payload")
    if not isinstance(payload, dict):
        await reject(websocket, *ERR_BAD_MESSAGE, config)
        return
    card_id = payload.get("card_id")
    try:
        lines = build_apply_lines(card_id, payload, utcnow_iso())
    except ValueError as exc:
        print("apply_result peer=%s reason=bad_shape %s" % (peer, exc),
              flush=True)
        await reject(websocket, *ERR_BAD_MESSAGE, config)
        return
    category = payload.get("category") or "uncategorized"
    try:
        name = append_correction_lines(config.corrections_dir, category,
                                       lines)
    except OSError as exc:
        print("apply_result peer=%s card_id=%r write_failed %r"
              % (peer, card_id, exc), flush=True)
        await reject(websocket, *ERR_WRITE_FAILED, config)
        return
    reply = {"type": "apply_result_ack", "card_id": card_id,
             "category": safe_name(category), "written": len(lines),
             "path": name, "received_at": utcnow_iso()}
    try:
        await send_json(websocket, reply, config)
    except Exception as exc:
        print("peer=%s send_failed %r" % (peer, exc), flush=True)
        return
    print("apply_result peer=%s card_id=%r category=%s written=%d "
          "path=%s" % (peer, card_id, safe_name(category), len(lines),
                       name), flush=True)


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
    # Close reasons ride in a control frame (max 125 bytes payload):
    # truncate, the full message already went out in the error body.
    reason = ("%s: %s" % (code, message))[:120]
    await websocket.close(code=1008, reason=reason)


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
    msg_type = msg.get("type") if isinstance(msg, dict) else None
    if msg_type not in ("snapshot", "fill_plan_request", "apply_result"):
        print("reject peer=%s reason=bad_shape bytes=%d"
              % (peer, len(raw)), flush=True)
        await reject(websocket, *ERR_BAD_MESSAGE, config)
        return
    if msg_type == "snapshot" and "payload" not in msg:
        print("reject peer=%s reason=bad_shape bytes=%d"
              % (peer, len(raw)), flush=True)
        await reject(websocket, *ERR_BAD_MESSAGE, config)
        return
    if not check_token(msg.get("token"), config):
        print("reject peer=%s reason=bad_token bytes=%d type=%s"
              % (peer, len(raw), msg_type), flush=True)
        await reject(websocket, *ERR_BAD_TOKEN, config)
        return
    if msg_type == "fill_plan_request":
        await handle_fill_plan_request(websocket, msg, config, peer)
        return
    if msg_type == "apply_result":
        await handle_apply_result(websocket, msg, config, peer)
        return
    payload = msg["payload"]
    # Stage 4: relay a copy for the host-side pipeline executor, then echo
    # exactly as before (plus an additive request_id; Stage-2 clients that
    # only read type/payload keep working).
    received_at = utcnow_iso()
    request_id = compute_request_id(payload)
    relay_path = write_relay_file(config.relay_dir, request_id, payload,
                                  received_at)
    # Brand harvest (best-effort, never breaks the echo): learn
    # owner-entered brand name -> element id pairs from accepted
    # snapshots into knowledge/corrections/brand_dict.json.
    try:
        harvest_report = harvest_payload(
            payload, os.path.join(config.corrections_dir,
                                  BRAND_DICT_FILENAME))
    except Exception as exc:  # fail-open relay: harvest must not break echo
        harvest_report = {"added": 0, "updated": 0, "pairs": []}
        print("brand harvest skipped request_id=%s %r"
              % (request_id, exc), flush=True)
    if harvest_report.get("added") or harvest_report.get("updated"):
        print("brand harvest request_id=%s added=%d updated=%d pairs=%s"
              % (request_id, harvest_report["added"],
                 harvest_report["updated"], harvest_report["pairs"]),
              flush=True)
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
