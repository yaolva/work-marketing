"""Stage 4 executor tests: batching, idempotency, retry, validation wiring.

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests
No network: `opencode run` is replaced by stub runners.
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import host_executor as hx  # noqa: E402


SNAPSHOT = {
    "card_id": "900001",
    "fields": [
        {"label": "Drill set", "field_id": "NAME", "type": "text",
         "options": None, "value": "Drill set 4-12mm", "locked": True},
        {"label": "Артикул", "field_id": "PROP[104][n0]", "type": "text",
         "options": None, "value": "202367", "locked": True},
        {"label": "Диаметр (мм)", "field_id": "PROP[31][n0]", "type": "text",
         "options": None, "value": "", "locked": False},
        {"label": "Единицы измерения", "field_id": "PROP[33][n0]",
         "type": "select",
         "options": [{"value": "12", "text": "шт"},
                     {"value": "13", "text": "уп"}],
         "value": "", "locked": False},
    ],
}

PROFILE = {
    "fields": [
        {"name": "Диаметр (мм)", "code": "PROP[31]",
         "value_type": "number", "examples": ["13,8"]},
        {"name": "Единицы измерения", "code": "PROP[33]",
         "value_type": "select", "examples": ["уп", "шт"]},
    ],
}


def use_dirs(monkeypatch, tmp_path):
    root = str(tmp_path)
    monkeypatch.setattr(hx, "REQUEST_DIR", os.path.join(root, "requests"))
    monkeypatch.setattr(hx, "RESULT_DIR", os.path.join(root, "results"))
    monkeypatch.setattr(hx, "STATUS_DIR", os.path.join(root, "status"))
    profile_path = os.path.join(root, "drills.json")
    with open(profile_path, "w", encoding="utf-8") as f:
        json.dump(PROFILE, f)
    monkeypatch.setattr(hx, "PROFILE_PATH", profile_path)
    hx.ensure_dirs()
    return root


def drop_request(request_id, payload=None):
    hx.ensure_dirs()
    envelope = {"request_id": request_id, "received_at": "2026-01-01T00:00:00",
                "payload": payload if payload is not None else dict(SNAPSHOT)}
    path = os.path.join(hx.REQUEST_DIR, request_id + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(envelope, f)
    return path


def stub_ok(items_by_rid, seen=None):
    def runner(_prompt_file):
        if seen is not None:
            seen.append(1)
        return True, json.dumps(items_by_rid), ""
    return runner


def test_batch_fields_omits_locked():
    fields = hx.batch_fields(SNAPSHOT)
    ids = [f["field_id"] for f in fields]
    assert "NAME" not in ids
    assert "PROP[104][n0]" not in ids
    assert "PROP[31][n0]" in ids
    ident = hx.identity_of(SNAPSHOT)
    assert ident == {"name": "Drill set 4-12mm", "article": "202367"}


def test_process_batch_validates_before_writing(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path)
    rid = "900001-abc"
    agent_items = {rid: [
        {"field_id": "PROP[31][n0]", "value": "13,8",
         "source_url": ["https://maker.example/spec"], "confidence": 0.9,
         "needs_manual_review": False},
        {"field_id": "NAME", "value": "HACKED NAME",  # locked: stripped
         "source_url": ["https://x.example"], "confidence": 1.0,
         "needs_manual_review": False},
        {"field_id": "PROP[33][n0]", "value": "коробка",  # bad option
         "source_url": ["https://shop.example/p"], "confidence": 0.8,
         "needs_manual_review": False},
    ]}
    batch = [{"request_id": rid, "payload": dict(SNAPSHOT)}]
    outcomes = hx.process_batch(batch, PROFILE, runner=stub_ok(agent_items))
    assert outcomes[rid]["ok"] is True
    with open(os.path.join(hx.RESULT_DIR, rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    items = {i["field_id"]: i for i in result["fill_plan"]["items"]}
    assert "NAME" not in items  # stripped, never in a result file
    assert items["PROP[31][n0]"]["needs_manual_review"] is False
    assert items["PROP[33][n0]"]["needs_manual_review"] is True
    assert (result["validation"]["stripped_locked"] == ["NAME"])
    assert result["agent_items_raw"] == agent_items[rid]


def test_retry_once_then_error(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path)
    calls = []

    def failing(_prompt_file):
        calls.append(1)
        return False, "", "boom"

    batch = [{"request_id": "900001-retry", "payload": dict(SNAPSHOT)}]
    outcomes = hx.process_batch(batch, PROFILE, runner=failing)
    assert outcomes["900001-retry"]["ok"] is False
    assert outcomes["900001-retry"]["invocations"] == hx.MAX_ATTEMPTS == 2
    assert len(calls) == 2
    assert not os.path.exists(os.path.join(hx.RESULT_DIR,
                                           "900001-retry.json"))


def test_retry_recovers_on_second_attempt(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path)
    rid = "900001-flaky"
    calls = []

    def flaky(_prompt_file):
        calls.append(1)
        if len(calls) == 1:
            return False, "", "transient"
        return True, json.dumps({rid: []}), ""

    outcomes = hx.process_batch([{"request_id": rid,
                                  "payload": dict(SNAPSHOT)}],
                                PROFILE, runner=flaky)
    assert outcomes[rid]["ok"] is True
    assert len(calls) == 2


def test_run_once_idempotent_and_batches(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path)
    monkeypatch.setattr(hx, "BATCH_SIZE", 1)
    drop_request("900001-one")
    drop_request("900001-two")
    seen = []
    summary = hx.run_once(runner=stub_ok({"900001-one": [], "900001-two": []},
                                         seen))
    assert summary == {"pending": 2, "done": 2, "errors": 0,
                       "invocations": 2, "elapsed_s": summary["elapsed_s"]}
    assert len(seen) == 2  # one opencode invocation per batch
    # Second run: both done, runner must not be called again.
    seen.clear()
    summary2 = hx.run_once(runner=stub_ok({}, seen))
    assert summary2["done"] == 0 and summary2["pending"] == 0
    assert seen == []


def test_run_once_error_status_leaves_no_result(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path)
    drop_request("900001-bad")

    def bad_output(_prompt_file):
        return True, "not json at all", ""

    summary = hx.run_once(runner=bad_output)
    assert summary["errors"] == 1
    status = hx.read_status("900001-bad")
    assert status["state"] == "error"
    assert "unparseable" in (status["error"] or "")
    assert not os.path.isfile(os.path.join(hx.RESULT_DIR, "900001-bad.json"))


def test_batch_temp_file_is_writable(tmp_path, monkeypatch):
    path = hx.batch_temp_file()
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write("{}")
        assert os.path.isfile(path)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def test_summary_counts_actual_process_calls_per_batch(monkeypatch, tmp_path):
    """Reviewer item 1: one `opencode run` call serving 3 requests counts
    as 1 invocation in the summary, not 3."""
    use_dirs(monkeypatch, tmp_path)
    monkeypatch.setattr(hx, "BATCH_SIZE", 10)
    drop_request("900001-a")
    drop_request("900001-b")
    drop_request("900001-c")
    seen = []
    items = {"900001-a": [], "900001-b": [], "900001-c": []}
    summary = hx.run_once(runner=stub_ok(items, seen))
    assert summary["pending"] == 3
    assert summary["done"] == 3 and summary["errors"] == 0
    assert len(seen) == 1  # a single batch = a single process call
    assert summary["invocations"] == 1
    for rid in items:
        assert hx.read_status(rid)["invocations"] == 1


def test_pending_requests_sorted_by_received_at(monkeypatch, tmp_path):
    """Reviewer item 4: processing order is chronological by received_at,
    not filename order."""
    use_dirs(monkeypatch, tmp_path)
    hx.ensure_dirs()
    for rid, stamp in [("900001-late", "2026-03-03T00:00:00+00:00"),
                       ("900001-early", "2026-01-01T00:00:00+00:00"),
                       ("900001-mid", "2026-02-02T00:00:00+00:00")]:
        envelope = {"request_id": rid, "received_at": stamp,
                    "payload": dict(SNAPSHOT)}
        with open(os.path.join(hx.REQUEST_DIR, rid + ".json"), "w",
                  encoding="utf-8") as f:
            json.dump(envelope, f)
    order = [item["request_id"] for item in hx.pending_requests()]
    assert order == ["900001-early", "900001-mid", "900001-late"]
