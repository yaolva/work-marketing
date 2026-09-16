"""Stage 4 host-side pipeline executor (host-native, stdlib only).

File-drop relay half of the bridge->opencode hop (MAP.md Decision #7):
the containerized bridge drops card_snapshot envelopes into
knowledge/pipeline/requests/ (bind-mounted, writable); this script runs
on the HOST (the container must never shell out to host binaries),
processes pending requests in BATCHES via `opencode run`, validates every
fill_plan with bridge.validator, and writes one result + one status file
per request for the container to serve back to the userscript.

Layout under <repo>/knowledge/pipeline/:
    requests/<request_id>.json   envelope {request_id, received_at, payload}
    results/<request_id>.json    validated fill_plan + audit trail
    status/<request_id>.json     {state: done|error, attempts, ...}

Idempotency: a request whose status file says done (or that already has
a result file) is never re-processed; re-sent snapshots reuse the same
request_id (server.compute_request_id), so at-most-once holds.
Failures: a failed `opencode run` (nonzero exit / timeout / unparseable
output) is retried ONCE in-run; after that the request is marked error
and left for the next run (error does NOT block later reprocessing).
Locked fields never reach a result file (validator strips them).

This module does NO network fetching itself: the only network use is
inside the `opencode run` child process (its agents).

Usage:
    python3 bridge/host_executor.py [--once] [--watch 15]
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

try:
    from validator import validate_fill_plan
except ImportError:  # allow `python3 bridge/host_executor.py` from repo root
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from validator import validate_fill_plan

# ---- Configurable values: env var or named constant, never hardcoded ----
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PIPELINE_DIR = os.environ.get("PIPELINE_DIR",
                              os.path.join(REPO_ROOT, "knowledge", "pipeline"))
REQUEST_DIR = os.environ.get("PIPELINE_REQUEST_DIR",
                             os.path.join(PIPELINE_DIR, "requests"))
RESULT_DIR = os.environ.get("PIPELINE_RESULT_DIR",
                            os.path.join(PIPELINE_DIR, "results"))
STATUS_DIR = os.environ.get("PIPELINE_STATUS_DIR",
                            os.path.join(PIPELINE_DIR, "status"))
PROFILE_PATH = os.environ.get(
    "PIPELINE_PROFILE",
    os.path.join(REPO_ROOT, "knowledge", "categories", "drills.json"))
CATEGORY = os.environ.get("PIPELINE_CATEGORY", "drills")

BATCH_SIZE = int(os.environ.get("PIPELINE_BATCH_SIZE", "3"))
OPENCODE_TIMEOUT_S = float(os.environ.get("PIPELINE_OPENCODE_TIMEOUT", "600"))
FILLDRAFT_AGENT = os.environ.get("PIPELINE_AGENT", "filldraft")
MODEL = os.environ.get("PIPELINE_MODEL", "")
MAX_ATTEMPTS = 2  # first try + exactly one retry
WATCH_INTERVAL_S = float(os.environ.get("PIPELINE_WATCH_INTERVAL", "15"))

_BUNDLED_OPENCODE = os.path.expanduser("~/.opencode/bin/opencode")
OPENCODE_BIN = os.environ.get("OPENCODE_BIN",
                              _BUNDLED_OPENCODE
                              if os.path.isfile(_BUNDLED_OPENCODE)
                              else "opencode")

BATCH_INSTRUCTION = (
    "Propose fill_plan values for EVERY request in the attached batch file. "
    "Output ONLY the JSON object keyed by request_id, no prose, no fences."
)


def utcnow_iso():
    return datetime.now(timezone.utc).isoformat()


def ensure_dirs():
    for path in (REQUEST_DIR, RESULT_DIR, STATUS_DIR):
        os.makedirs(path, exist_ok=True)


def load_json_file(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def write_json_file(path, obj):
    tmp_fd, tmp_path = tempfile.mkstemp(dir=os.path.dirname(path),
                                        prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def status_path(request_id):
    return os.path.join(STATUS_DIR, request_id + ".json")


def result_path(request_id):
    return os.path.join(RESULT_DIR, request_id + ".json")


def read_status(request_id):
    try:
        data = load_json_file(status_path(request_id))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_status(request_id, state, attempts, error=None, result=None,
                 invocations=0):
    write_json_file(status_path(request_id), {
        "request_id": request_id,
        "state": state,
        "attempts": attempts,
        "invocations": invocations,
        "result": result,
        "error": error,
        "updated_at": utcnow_iso(),
    })


def pending_requests():
    """Envelopes in REQUEST_DIR not yet done, oldest-received first.

    Processing order is chronological by envelope received_at (ISO-8601;
    lexicographic order matches chronological order for the UTC stamps the
    bridge writes). Envelopes without a timestamp sort last; the file name
    breaks ties deterministically.
    """
    try:
        names = sorted(os.listdir(REQUEST_DIR))
    except FileNotFoundError:
        return []
    staged = []
    for name in names:
        if not name.endswith(".json") or name.startswith(".tmp-"):
            continue
        request_id = name[:-len(".json")]
        if read_status(request_id).get("state") == "done":
            continue
        if os.path.isfile(result_path(request_id)):
            # Result exists but no done-status (e.g. interrupted run):
            # adopt it instead of re-processing.
            write_status(request_id, "done", attempts=0,
                         result=os.path.basename(result_path(request_id)))
            continue
        try:
            envelope = load_json_file(os.path.join(REQUEST_DIR, name))
        except (OSError, ValueError):
            continue
        if not isinstance(envelope, dict) or "payload" not in envelope:
            continue
        received_at = envelope.get("received_at")
        if not isinstance(received_at, str):
            received_at = ""
        staged.append((received_at, name, {
            "request_id": envelope.get("request_id", request_id),
            "payload": envelope.get("payload", {}),
        }))
    staged.sort(key=lambda entry: (entry[0] == "", entry[0], entry[1]))
    return [item for _, _, item in staged]


def identity_of(snapshot):
    """Product identity for the draft prompt (search keys, NOT proposals)."""
    name, article = None, None
    fields = snapshot.get("fields", []) if isinstance(snapshot, dict) else []
    for field in fields:
        if not isinstance(field, dict):
            continue
        value = field.get("value")
        if isinstance(value, bool) or value is None:
            continue
        text = str(value).strip()
        if not text:
            continue
        if field.get("field_id") == "NAME":
            name = text
        label = str(field.get("label", "")).casefold()
        if "артикул" in label and article is None:
            article = text
    if name is None and isinstance(snapshot, dict):
        name = str(snapshot.get("card_id", ""))
    return {"name": name, "article": article}


def batch_fields(snapshot):
    """Unlocked snapshot fields for the draft prompt.

    Locked fields are omitted entirely (validator strips them downstream
    anyway); NAME/article travel inside `identity` marked DO-NOT-PROPOSE.
    """
    out = []
    fields = snapshot.get("fields", []) if isinstance(snapshot, dict) else []
    for field in fields:
        if not isinstance(field, dict):
            continue
        if field.get("locked"):
            continue
        field_id = field.get("field_id")
        if not field_id:
            continue
        out.append({
            "field_id": str(field_id),
            "label": str(field.get("label", "")),
            "type": str(field.get("type", "")),
            "options": field.get("options"),
            "value": field.get("value"),
        })
    return out


def profile_excerpt(profile):
    """Compact field contract for the prompt (examples truncated)."""
    excerpt = []
    if not isinstance(profile, dict):
        return excerpt
    catalog = []
    for key in ("fields", "extra_fields"):
        items = profile.get(key, [])
        if isinstance(items, list):
            catalog.extend(items)
    for field in catalog:
        if not isinstance(field, dict):
            continue
        examples = field.get("examples", [])
        if not isinstance(examples, list):
            examples = [examples]
        excerpt.append({
            "name": field.get("name") or field.get("label", ""),
            "code": field.get("code", ""),
            "value_type": field.get("value_type", ""),
            "absent": bool(field.get("absent_for_category", False)),
            "examples": [str(e)[:120] for e in examples[:3]
                         if str(e).strip()],
        })
    return excerpt


def build_batch_file(batch, profile, dest_path):
    doc = {
        "category": CATEGORY,
        "profile_contract": profile_excerpt(profile),
        "locked_note": ("DO-NOT-PROPOSE: NAME, CODE, article / barcode / "
                        "stock fields. They appear under identity for "
                        "search context only."),
        "batch": [
            {"request_id": item["request_id"],
             "card_id": item["payload"].get("card_id"),
             "identity": identity_of(item["payload"]),
             "fields": batch_fields(item["payload"])}
            for item in batch
        ],
    }
    with open(dest_path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    return dest_path


def default_runner(prompt_file):
    """Invoke `opencode run` on the batch file; return (ok, stdout, err).

    cwd is pinned to the repo root so the project-level agent
    (.opencode/agents/<FILLDRAFT_AGENT>.md) always resolves, no matter
    where the executor process was launched from.
    """
    cmd = [OPENCODE_BIN, "run", "--agent", FILLDRAFT_AGENT]
    if MODEL:
        cmd += ["--model", MODEL]
    cmd += ["--file", prompt_file, BATCH_INSTRUCTION]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=OPENCODE_TIMEOUT_S, cwd=REPO_ROOT)
    except subprocess.TimeoutExpired as exc:
        return False, "", "timeout after %ss: %s" % (OPENCODE_TIMEOUT_S, exc)
    except OSError as exc:
        return False, "", "cannot start opencode: %s" % exc
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-2000:]
        return False, proc.stdout or "", "exit %s: %s" % (proc.returncode, tail)
    return True, proc.stdout or "", ""


def batch_temp_file():
    """A writable temp path for the batch prompt file.

    Prefers the shared /tmp/opencode dir when it exists AND is writable,
    otherwise falls back to the default temp dir.
    """
    shared = "/tmp/opencode"
    directory = None
    if os.path.isdir(shared) and os.access(shared, os.W_OK | os.X_OK):
        directory = shared
    fd, path = tempfile.mkstemp(prefix="fillbatch-", suffix=".json",
                                 dir=directory)
    os.close(fd)
    return path


def extract_result_object(text):
    """Parse the agent's JSON object (first '{' .. last '}')."""
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object found in agent output "
                         "(%d chars)" % len(text))
    return json.loads(text[start:end + 1])


def process_batch(batch, profile, runner=default_runner):
    """Run one batch; return per-request outcomes.

    outcomes: {request_id: {"ok": bool, "result_file": str|None,
                            "error": str|None, "invocations": int}}.
    "invocations" is the ACTUAL number of `opencode run` process calls
    made for the batch (first try + at most one retry, shared by the whole
    batch) — every request in the batch reports that same count.
    """
    outcomes = {item["request_id"]: {"ok": False, "result_file": None,
                                     "error": None, "invocations": 0}
                for item in batch}
    if not batch:
        return outcomes
    prompt_file = batch_temp_file()
    try:
        build_batch_file(batch, profile, prompt_file)
        parsed, error, invocations = None, None, 0
        for _attempt in range(MAX_ATTEMPTS):
            invocations += 1
            ok, stdout, err = runner(prompt_file)
            if not ok:
                error = err
                continue
            try:
                parsed = extract_result_object(stdout)
                error = None
                break
            except ValueError as exc:
                error = "unparseable agent output: %s" % exc
        for item in batch:
            rid = item["request_id"]
            outcomes[rid]["invocations"] = invocations
            if parsed is None:
                outcomes[rid]["error"] = error or "opencode failed"
                continue
            if not isinstance(parsed, dict) or rid not in parsed:
                outcomes[rid]["error"] = ("agent output omitted "
                                          "request_id %s" % rid)
                continue
            raw_items = parsed[rid]
            if not isinstance(raw_items, list):
                outcomes[rid]["error"] = ("agent items for %s are not "
                                          "a list" % rid)
                continue
            # Validate BEFORE writing: locked stripped, bad items forced
            # into needs_manual_review, empty values dropped.
            report = validate_fill_plan({"items": raw_items},
                                        item["payload"], profile)
            result = {
                "request_id": rid,
                "card_id": item["payload"].get("card_id"),
                "category": CATEGORY,
                "produced_at": utcnow_iso(),
                "agent": FILLDRAFT_AGENT,
                "model": MODEL or "session-default",
                "attempts": invocations,
                "fill_plan": {"items": report["items"]},
                "validation": {
                    "stripped_locked": report["stripped_locked"],
                    "dropped": report["dropped"],
                    "forced_review": report["forced_review"],
                },
                "agent_items_raw": raw_items,
            }
            write_json_file(result_path(rid), result)
            outcomes[rid]["ok"] = True
            outcomes[rid]["result_file"] = os.path.basename(result_path(rid))
    finally:
        try:
            os.unlink(prompt_file)
        except OSError:
            pass
    return outcomes


def run_once(runner=default_runner):
    """One pass over all pending requests. Returns a summary dict.

    summary["invocations"] is the actual number of `opencode run`
    process calls made on this pass (one per batch attempt, not
    per request).
    """
    ensure_dirs()
    try:
        with open(PROFILE_PATH, "r", encoding="utf-8") as f:
            profile = json.load(f)
    except (OSError, ValueError) as exc:
        print("cannot load profile %s: %s" % (PROFILE_PATH, exc), flush=True)
        return {"pending": 0, "done": 0, "errors": 0, "invocations": 0,
                "elapsed_s": 0.0, "fatal": str(exc)}
    pending = pending_requests()
    summary = {"pending": len(pending), "done": 0, "errors": 0,
               "invocations": 0, "elapsed_s": 0.0}
    if not pending:
        print("executor: no pending requests in %s" % REQUEST_DIR, flush=True)
        return summary
    started = time.monotonic()
    batches = [pending[i:i + BATCH_SIZE]
               for i in range(0, len(pending), BATCH_SIZE)]
    for batch in batches:
        outcomes = process_batch(batch, profile, runner)
        # Actual `opencode run` calls: counted ONCE per batch (every
        # request in a batch shares the same invocations count, so summing
        # per-request would multiply one call by the batch size).
        if outcomes:
            summary["invocations"] += max(
                outcome["invocations"] for outcome in outcomes.values())
        for rid, outcome in outcomes.items():
            prior = read_status(rid)
            attempts = int(prior.get("attempts", 0)) + outcome["invocations"]
            if outcome["ok"]:
                write_status(rid, "done", attempts,
                             result=outcome["result_file"],
                             invocations=outcome["invocations"])
                summary["done"] += 1
                print("executor: %s done (%s)" % (rid, outcome["result_file"]),
                      flush=True)
            else:
                write_status(rid, "error", attempts, error=outcome["error"],
                             invocations=outcome["invocations"])
                summary["errors"] += 1
                print("executor: %s ERROR %s" % (rid, outcome["error"]),
                      flush=True)
    summary["elapsed_s"] = time.monotonic() - started
    print("executor: pending=%d done=%d errors=%d invocations=%d "
          "elapsed=%.1fs" % (summary["pending"], summary["done"],
                             summary["errors"], summary["invocations"],
                             summary["elapsed_s"]), flush=True)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true",
                        help="single pass over pending requests, then exit")
    parser.add_argument("--watch", type=float, default=0.0,
                        help="poll every N seconds instead of exiting")
    args = parser.parse_args(argv)
    interval = args.watch or (WATCH_INTERVAL_S if not args.once else 0.0)
    if not interval:
        summary = run_once()
        return 1 if summary.get("errors") or summary.get("fatal") else 0
    print("executor: watching %s every %ss (Ctrl-C to stop)"
          % (REQUEST_DIR, interval), flush=True)
    try:
        while True:
            run_once()
            time.sleep(interval)
    except KeyboardInterrupt:
        print("executor: stopped", flush=True)
        return 0


if __name__ == "__main__":
    sys.exit(main())
