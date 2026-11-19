"""Re-send detection tests: request file mtime vs status updated_at.

A re-sent snapshot reuses the same request_id, so the bridge overwrites
the request file — its mtime ends up NEWER than the status file's
updated_at. Such a file counts as PENDING again (normal path; compose
cards go through the fingerprint cache check). A file mtime at or
before updated_at is a true duplicate and stays skipped.

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests
No network: `opencode run` is replaced by stub runners and the compose
fetch stage is stubbed (offline).
"""

import json
import os
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import host_executor as hx  # noqa: E402


PROFILE = {
    "fields": [
        {"name": "Диаметр (мм)", "code": "PROP[31]",
         "value_type": "number", "examples": ["13,8"]},
        {"name": "Полное описание", "code": "DETAIL_TEXT",
         "value_type": "html_text", "examples": []},
        {"name": "Особенности", "code": "PROP[468]",
         "value_type": "html_text", "examples": []},
    ],
}

URLS = ["https://maker.example/p1", "https://maker.example/p2"]


def healthy_compose_items():
    """Gate-passing compose stub output (4 items, long DETAIL_TEXT with
    fixed six blocks): the sanity gate must NOT retry these."""
    body = ("<p>Intro paragraph. " + "Текст. " * 400 + "</p>"
            '<p class="marked">Обратите внимание: соблюдайте режимы.</p>'
            "<h2>Преимущества</h2><ul><li>Прочность.</li></ul>"
            "<h2>Сферы применения</h2><ul><li>Машиностроение.</li></ul>"
            "<h2>Размеры</h2>"
            "<table><tr><th>Обозначение</th></tr>"
            "<tr><td>A1</td></tr><tr><td>A2</td></tr>"
            "<tr><td>A3</td></tr></table>")
    assert len(body) > 1500

    def item(field_id, value):
        return {"field_id": field_id, "label": field_id, "value": value,
                "source_url": ["https://maker.example/p1"],
                "confidence": 0.9, "needs_manual_review": False}

    return [item("DETAIL_TEXT", body),
            item("PROP[468][n0]",
                 "<ul><li>Применяется для работ</li></ul>"),
            item("PROP[31][n0]", "13,8"),
            item("PROP[506][n0]", "a, b, c, d, e")]

SNAPSHOT = {
    "card_id": "900200",
    "fields": [
        {"label": "Drill set", "field_id": "NAME", "type": "text",
         "options": None, "value": "Drill set 4-12mm", "locked": True},
        {"label": "Диаметр (мм)", "field_id": "PROP[31][n0]", "type": "text",
         "options": None, "value": "", "locked": False},
    ],
}

AGENT_ITEMS = [
    {"field_id": "DETAIL_TEXT", "label": "Полное описание",
     "value": "<p>Composed parent description with size table.</p>",
     "source_url": ["https://maker.example/p1"], "confidence": 0.9,
     "needs_manual_review": False},
]


def use_dirs(monkeypatch, tmp_path):
    root = str(tmp_path)
    monkeypatch.setattr(hx, "REQUEST_DIR", os.path.join(root, "requests"))
    monkeypatch.setattr(hx, "RESULT_DIR", os.path.join(root, "results"))
    monkeypatch.setattr(hx, "STATUS_DIR", os.path.join(root, "status"))
    monkeypatch.setattr(hx, "SERIES_DIR", os.path.join(root, "series"))
    monkeypatch.setattr(hx, "CATEGORIES_DIR", root)
    # No-exemplar legacy path: an empty exemplar dir (the real repo
    # exemplars would otherwise resolve here for the prompt attach).
    empty_exemplars = os.path.join(root, "exemplars-empty")
    os.makedirs(empty_exemplars, exist_ok=True)
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", empty_exemplars)
    monkeypatch.setattr(hx, "REGISTRY_PATH",
                        os.path.join(root, "registry.json"))
    prompt_path = os.path.join(root, "filldraft.md")
    with open(prompt_path, "w", encoding="utf-8") as f:
        f.write("compose prompt v1\n")
    monkeypatch.setattr(hx, "COMPOSE_PROMPT_PATH", prompt_path)
    for slug in ("drills", "turning-tools"):
        with open(os.path.join(root, slug + ".json"), "w",
                  encoding="utf-8") as f:
            json.dump(PROFILE, f)
    with open(os.path.join(root, "registry.json"), "w",
              encoding="utf-8") as f:
        json.dump({}, f)
    monkeypatch.setattr(hx, "fetch_compose_attachments",
                        lambda urls, request_id, work_parent=None: {
                            "request_id": request_id, "pages": [],
                            "manifest": None, "work_dir": None})
    hx.ensure_dirs()
    return root


def drop_request(request_id, payload):
    envelope = {"request_id": request_id,
                "received_at": "2026-01-01T00:00:00",
                "payload": payload}
    path = os.path.join(hx.REQUEST_DIR, request_id + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(envelope, f)
    return path


def compose_snapshot(card_id, urls):
    return {
        "card_id": card_id,
        "fields": [
            {"label": "Полное описание", "field_id": "DETAIL_TEXT",
             "type": "textarea", "options": None, "value": "",
             "locked": False},
            {"label": "Особенности", "field_id": "PROP[468][n0]",
             "type": "textarea", "options": None, "value": "",
             "locked": False},
        ],
        "owner_source_urls": list(urls),
        "owner_compose_parent": True,
    }


def write_done_status(request_id, age_s, result=None, note=None):
    """Done status with updated_at `age_s` seconds in the past."""
    stamp = datetime.fromtimestamp(time.time() - age_s,
                                   tz=timezone.utc).isoformat()
    doc = {"request_id": request_id, "state": "done", "attempts": 0,
           "invocations": 0, "result": result, "error": None,
           "updated_at": stamp}
    if note is not None:
        doc["note"] = note
    hx.write_json_file(hx.status_path(request_id), doc)
    return stamp


def drop_stored_result(request_id, card_id, agent_items,
                       fingerprint="current"):
    result = {
        "request_id": request_id,
        "card_id": card_id,
        "category": "drills",
        "produced_at": "2026-01-01T00:00:00+00:00",
        "agent": "filldraft",
        "model": "session-default",
        "attempts": 1,
        "fill_plan": {"items": []},
        "brand_ids_attached": 0,
        "validation": {"stripped_locked": [], "dropped": [],
                       "forced_review": []},
        "agent_items_raw": agent_items,
    }
    if fingerprint == "current":
        fingerprint = hx.compose_prompt_fingerprint()
    if fingerprint is not None:
        result["prompt_fingerprint"] = fingerprint
    path = os.path.join(hx.RESULT_DIR, request_id + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result, f)
    return path


def test_resend_newer_mtime_compose_cache_hit_no_agent(monkeypatch,
                                                       tmp_path):
    """Live case: done status (old) + re-sent request file (new mtime)
    with a matching fingerprint is picked up and served from cache —
    no agent run."""
    use_dirs(monkeypatch, tmp_path)
    card_id = "900201"
    rid = card_id + "-4b2f186806f4"
    drop_request(rid, compose_snapshot(card_id, URLS))
    drop_stored_result(rid, card_id, AGENT_ITEMS)
    write_done_status(rid, age_s=120, result=rid + ".json",
                      note="revalidated from cache (no agent run)")

    def runner(_prompt_file):
        raise AssertionError("agent must not run on fingerprint match")

    summary = hx.run_once(runner=runner)
    assert summary["pending"] == 1
    assert summary["done"] == 1 and summary["errors"] == 0
    assert summary["invocations"] == 0
    with open(os.path.join(hx.RESULT_DIR, rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    assert result["agent_items_raw"] == AGENT_ITEMS


def test_resend_newer_mtime_compose_cache_miss_runs_agent(monkeypatch,
                                                          tmp_path):
    """Same re-send shape but a stale prompt fingerprint: the normal
    path runs — a fresh agent compose."""
    use_dirs(monkeypatch, tmp_path)
    card_id = "900202"
    rid = card_id + "-4b2f186806f4"
    drop_request(rid, compose_snapshot(card_id, URLS))
    drop_stored_result(rid, card_id, AGENT_ITEMS,
                       fingerprint="0" * 64)
    write_done_status(rid, age_s=120, result=rid + ".json",
                      note="revalidated from cache (no agent run)")

    calls = []

    def runner(prompt_file):
        calls.append(prompt_file)
        with open(prompt_file, encoding="utf-8") as f:
            doc = json.load(f)
        batch_rid = doc["batch"][0]["request_id"]
        return True, json.dumps({batch_rid: healthy_compose_items()}), ""

    summary = hx.run_once(runner=runner)
    assert len(calls) == 1
    assert summary["invocations"] == 1
    assert summary["done"] == 1 and summary["errors"] == 0


def test_resend_newer_mtime_plain_card_runs_agent(monkeypatch, tmp_path):
    """Plain card re-send (newer file mtime, stored result present under
    the same name): the adopt-branch must not swallow it — agent runs."""
    use_dirs(monkeypatch, tmp_path)
    rid = "900203-abc123"
    drop_request(rid, dict(SNAPSHOT))
    with open(os.path.join(hx.RESULT_DIR, rid + ".json"), "w",
              encoding="utf-8") as f:
        json.dump({"request_id": rid, "stale": True}, f)
    write_done_status(rid, age_s=120, result=rid + ".json")

    calls = []

    def runner(_prompt_file):
        calls.append(1)
        return True, json.dumps({rid: []}), ""

    summary = hx.run_once(runner=runner)
    assert len(calls) == 1
    assert summary["done"] == 1 and summary["errors"] == 0
    with open(os.path.join(hx.RESULT_DIR, rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    assert "stale" not in result
    assert result["fill_plan"]["items"] == []


def test_duplicate_older_mtime_skipped(monkeypatch, tmp_path):
    """File mtime older than status updated_at: true duplicate —
    skipped, runner never called."""
    use_dirs(monkeypatch, tmp_path)
    rid = "900204-abc123"
    path = drop_request(rid, dict(SNAPSHOT))
    write_done_status(rid, age_s=120, result=rid + ".json")
    old = time.time() - 300
    os.utime(path, (old, old))

    assert hx.pending_requests() == []

    def runner(_prompt_file):
        raise AssertionError("agent must not run for a duplicate")

    summary = hx.run_once(runner=runner)
    assert summary["pending"] == 0
    assert summary["done"] == 0 and summary["errors"] == 0


def test_resend_boundary_equal_mtime_skipped(monkeypatch):
    """mtime exactly equal to updated_at is NOT a re-send (dedup kept).

    Pinned at helper level with a stubbed mtime so no float-dust from
    the filesystem can flip the strict-greater comparison.
    """
    status = {"state": "done",
              "updated_at": "2026-11-15T14:24:57.153155+00:00"}
    epoch = hx._status_updated_at_epoch(status["updated_at"])
    assert epoch is not None
    monkeypatch.setattr(hx.os.path, "getmtime", lambda _p: epoch)
    assert hx._request_is_resend("/nonexistent/x.json", status) is False
    monkeypatch.setattr(hx.os.path, "getmtime", lambda _p: epoch + 1.0)
    assert hx._request_is_resend("/nonexistent/x.json", status) is True
    monkeypatch.setattr(hx.os.path, "getmtime", lambda _p: epoch - 1.0)
    assert hx._request_is_resend("/nonexistent/x.json", status) is False
    # Missing/unparseable updated_at never counts as a re-send.
    assert hx._request_is_resend("/nonexistent/x.json",
                                 {"state": "done"}) is False
    assert hx._request_is_resend("/nonexistent/x.json",
                                 {"state": "done",
                                  "updated_at": "not-a-date"}) is False


def test_status_updated_at_parsing():
    """ISO variants: Z suffix and naive stamps (read as UTC) parse;
    garbage yields None."""
    assert hx._status_updated_at_epoch(
        "2026-11-15T14:24:57.153155+00:00") is not None
    assert hx._status_updated_at_epoch(
        "2026-11-15T14:24:57+00:00") is not None
    zulu = hx._status_updated_at_epoch("2026-11-15T14:24:57.153155Z")
    offset = hx._status_updated_at_epoch(
        "2026-11-15T14:24:57.153155+00:00")
    assert zulu == offset
    naive = hx._status_updated_at_epoch("2026-11-15T14:24:57.153155")
    assert naive == offset
    assert hx._status_updated_at_epoch("not-a-date") is None
    assert hx._status_updated_at_epoch("") is None
    assert hx._status_updated_at_epoch(None) is None
