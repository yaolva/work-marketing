"""Compose re-send cache tests (v1.3.35 recovery: no agent re-run).

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests
No network: `opencode run` is replaced by stub runners.
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import host_executor as hx  # noqa: E402
from validator import validate_fill_plan  # noqa: E402


PROFILE = {
    "fields": [
        {"name": "Полное описание", "code": "DETAIL_TEXT",
         "value_type": "html_text", "examples": []},
        {"name": "Особенности", "code": "PROP[468]",
         "value_type": "html_text", "examples": []},
    ],
}

URLS = ["https://maker.example/p1", "https://maker.example/p2"]

AGENT_ITEMS = [
    {"field_id": "DETAIL_TEXT", "label": "Полное описание",
     "value": "<p>Composed parent description with size table.</p>",
     "source_url": ["https://maker.example/p1"], "confidence": 0.9,
     "needs_manual_review": False},
    {"field_id": "PROP[468]", "label": "Особенности",
     "value": "<ul><li>Применяется для токарных работ</li></ul>",
     "source_url": ["https://maker.example/p2"], "confidence": 0.8,
     "needs_manual_review": False},
]


def use_dirs(monkeypatch, tmp_path):
    root = str(tmp_path)
    monkeypatch.setattr(hx, "REQUEST_DIR", os.path.join(root, "requests"))
    monkeypatch.setattr(hx, "RESULT_DIR", os.path.join(root, "results"))
    monkeypatch.setattr(hx, "STATUS_DIR", os.path.join(root, "status"))
    monkeypatch.setattr(hx, "SERIES_DIR", os.path.join(root, "series"))
    monkeypatch.setattr(hx, "CATEGORIES_DIR", root)
    monkeypatch.setattr(hx, "REGISTRY_PATH",
                        os.path.join(root, "registry.json"))
    # Fixed prompt file: the compose cache fingerprint is deterministic
    # here (the container image never ships .opencode/agents/filldraft.md).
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
    # Compose fetch stage (host-side page/image download): offline stub —
    # these tests pin resend-cache behavior, not the network stage
    # (covered in test_compose_attachments.py).
    monkeypatch.setattr(hx, "fetch_compose_attachments",
                        lambda urls, request_id, work_parent=None: {
                            "request_id": request_id, "pages": [],
                            "manifest": None, "work_dir": None})
    hx.ensure_dirs()
    return root


def snapshot(card_id, urls, compose=True, detail_locked=False):
    payload = {
        "card_id": card_id,
        "fields": [
            {"label": "Полное описание", "field_id": "DETAIL_TEXT",
             "type": "textarea", "options": None, "value": "",
             "locked": detail_locked},
            {"label": "Особенности", "field_id": "PROP[468][n0]",
             "type": "textarea", "options": None, "value": "",
             "locked": False},
        ],
        "owner_source_urls": list(urls),
    }
    if compose:
        payload["owner_compose_parent"] = True
    return payload


def drop_request(request_id, payload):
    envelope = {"request_id": request_id,
                "received_at": "2026-01-01T00:00:00",
                "payload": payload}
    path = os.path.join(hx.REQUEST_DIR, request_id + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(envelope, f)
    return path


def drop_stored_result(request_id, card_id, agent_items, fingerprint="current"):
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
        "validation": {"stripped_locked": ["DETAIL_TEXT"],
                       "dropped": [], "forced_review": []},
        "agent_items_raw": agent_items,
    }
    # "current" stamps the live prompt fingerprint (cache HIT); pass an
    # explicit hex for a STALE prompt (cache MISS) or None to omit the
    # key entirely (pre-fingerprint old results -> MISS).
    if fingerprint == "current":
        fingerprint = hx.compose_prompt_fingerprint()
    if fingerprint is not None:
        result["prompt_fingerprint"] = fingerprint
    path = os.path.join(hx.RESULT_DIR, request_id + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result, f)
    return path


def test_compose_resend_identical_links_skips_agent(monkeypatch, tmp_path,
                                                   capsys):
    """(a) compose re-send, same links: agent NOT invoked, DETAIL_TEXT kept."""
    use_dirs(monkeypatch, tmp_path)
    card_id = "900100"
    old_rid = card_id + "-oldhash1234"
    new_rid = card_id + "-newhash5678"
    # Stored run: old snapshot (DETAIL_TEXT arrived locked:true, stripped).
    drop_request(old_rid, snapshot(card_id, URLS, detail_locked=True))
    drop_stored_result(old_rid, card_id, AGENT_ITEMS)
    # Re-send: fixed userscript, DETAIL_TEXT now locked:false.
    drop_request(new_rid, snapshot(card_id, URLS, detail_locked=False))

    def runner(_prompt_file):
        raise AssertionError("agent must not run on compose re-send")

    summary = hx.run_once(runner=runner)
    assert summary["done"] == 1 and summary["errors"] == 0
    assert summary["invocations"] == 0
    out = capsys.readouterr().out
    assert ("executor: %s revalidated from cache "
            "(compose re-send, no agent run)" % new_rid) in out
    with open(os.path.join(hx.RESULT_DIR, new_rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    assert result["agent_items_raw"] == AGENT_ITEMS
    assert result["prompt_fingerprint"] == hx.compose_prompt_fingerprint()
    by_id = {item["field_id"]: item
             for item in result["fill_plan"]["items"]}
    # Re-validated against the NEW snapshot (locked:false): the composed
    # description survives, so the full plan serves.
    assert "DETAIL_TEXT" in by_id
    assert "PROP[468]" in by_id
    assert result["validation"]["stripped_locked"] == []
    status = hx.read_status(new_rid)
    assert status["state"] == "done"
    assert status["invocations"] == 0


def test_compose_resend_links_differ_runs_agent(monkeypatch, tmp_path):
    """(b) one link changed: normal path, agent invoked."""
    use_dirs(monkeypatch, tmp_path)
    card_id = "900101"
    old_rid = card_id + "-oldhash1234"
    new_rid = card_id + "-newhash5678"
    drop_request(old_rid, snapshot(card_id, URLS, detail_locked=True))
    drop_stored_result(old_rid, card_id, AGENT_ITEMS)
    changed = ["https://maker.example/p1", "https://maker.example/p3"]
    drop_request(new_rid, snapshot(card_id, changed, detail_locked=False))

    calls = []

    def runner(prompt_file):
        calls.append(prompt_file)
        with open(prompt_file, encoding="utf-8") as f:
            doc = json.load(f)
        rid = doc["batch"][0]["request_id"]
        return True, json.dumps({rid: []}), ""

    summary = hx.run_once(runner=runner)
    assert len(calls) == 1
    assert summary["invocations"] == 1
    assert summary["done"] == 1
    with open(os.path.join(hx.RESULT_DIR, new_rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    assert result["fill_plan"]["items"] == []


def test_non_compose_card_never_uses_cache(monkeypatch, tmp_path):
    """(c) plain card with a stored result: normal path, agent invoked."""
    use_dirs(monkeypatch, tmp_path)
    card_id = "900102"
    old_rid = card_id + "-oldhash1234"
    new_rid = card_id + "-newhash5678"
    drop_request(old_rid, snapshot(card_id, URLS, compose=False))
    drop_stored_result(old_rid, card_id, AGENT_ITEMS)
    drop_request(new_rid, snapshot(card_id, URLS, compose=False))

    calls = []

    def runner(prompt_file):
        calls.append(prompt_file)
        with open(prompt_file, encoding="utf-8") as f:
            doc = json.load(f)
        rid = doc["batch"][0]["request_id"]
        return True, json.dumps({rid: []}), ""

    summary = hx.run_once(runner=runner)
    assert len(calls) == 1
    assert summary["invocations"] == 1
    assert summary["done"] == 1


def test_validator_detail_text_lock_pin():
    """(d) DETAIL_TEXT locked:false passes, locked:true still stripped."""
    snap = {"card_id": "900103", "fields": [
        {"label": "dump «Внешние сервисы» " * 40,
         "field_id": "DETAIL_TEXT", "type": "textarea",
         "options": None, "value": "", "locked": False},
    ]}
    plan = {"items": [
        {"field_id": "DETAIL_TEXT", "label": "Полное описание",
         "value": "<p>Composed description.</p>",
         "source_url": ["https://maker.example/p1"],
         "confidence": 0.9, "needs_manual_review": False},
    ]}
    report = validate_fill_plan(plan, snap, PROFILE)
    assert [item["field_id"] for item in report["items"]] == ["DETAIL_TEXT"]
    assert report["stripped_locked"] == []
    snap["fields"][0]["locked"] = True
    report = validate_fill_plan(plan, snap, PROFILE)
    assert report["items"] == []
    assert report["stripped_locked"] == ["DETAIL_TEXT"]


def test_no_stored_result_runs_agent(monkeypatch, tmp_path):
    """First compose send (nothing cached): normal path, agent invoked."""
    use_dirs(monkeypatch, tmp_path)
    card_id = "900104"
    new_rid = card_id + "-newhash5678"
    drop_request(new_rid, snapshot(card_id, URLS, detail_locked=False))

    calls = []

    def runner(prompt_file):
        calls.append(prompt_file)
        return True, json.dumps({new_rid: []}), ""

    summary = hx.run_once(runner=runner)
    assert len(calls) == 1
    assert summary["done"] == 1


def test_newest_cached_result_wins(monkeypatch, tmp_path, capsys):
    """Newest same-card result with raw items is the cache source."""
    use_dirs(monkeypatch, tmp_path)
    card_id = "900105"
    old_rid = card_id + "-oldhash1234"
    staging_rid = card_id + "-staging9999"
    new_rid = card_id + "-newhash5678"
    drop_request(old_rid, snapshot(card_id, URLS, detail_locked=True))
    drop_stored_result(old_rid, card_id, AGENT_ITEMS)
    # A newer same-card file with EMPTY raw items is skipped, not fatal.
    drop_stored_result(staging_rid, card_id, [])
    import time
    future = time.time() + 5
    os.utime(os.path.join(hx.RESULT_DIR, staging_rid + ".json"),
             (future, future))
    drop_request(new_rid, snapshot(card_id, URLS, detail_locked=False))

    def runner(_prompt_file):
        raise AssertionError("agent must not run on compose re-send")

    summary = hx.run_once(runner=runner)
    assert summary["done"] == 1 and summary["invocations"] == 0
    with open(os.path.join(hx.RESULT_DIR, new_rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    assert "DETAIL_TEXT" in {item["field_id"]
                             for item in result["fill_plan"]["items"]}


def test_compose_fingerprint_match_serves_cache(monkeypatch, tmp_path,
                                               capsys):
    """(a2) stored prompt_fingerprint == current: served, agent skipped."""
    use_dirs(monkeypatch, tmp_path)
    card_id = "900106"
    old_rid = card_id + "-oldhash1234"
    new_rid = card_id + "-newhash5678"
    drop_request(old_rid, snapshot(card_id, URLS, detail_locked=True))
    drop_stored_result(old_rid, card_id, AGENT_ITEMS)
    drop_request(new_rid, snapshot(card_id, URLS, detail_locked=False))

    def runner(_prompt_file):
        raise AssertionError("agent must not run on fingerprint match")

    summary = hx.run_once(runner=runner)
    assert summary["done"] == 1 and summary["invocations"] == 0
    with open(os.path.join(hx.RESULT_DIR, new_rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    assert result["prompt_fingerprint"] == hx.compose_prompt_fingerprint()
    assert result["agent_items_raw"] == AGENT_ITEMS


def test_compose_fingerprint_mismatch_runs_agent(monkeypatch, tmp_path):
    """(b2) stale prompt_fingerprint: normal path, agent invoked."""
    use_dirs(monkeypatch, tmp_path)
    card_id = "900107"
    old_rid = card_id + "-oldhash1234"
    new_rid = card_id + "-newhash5678"
    drop_request(old_rid, snapshot(card_id, URLS, detail_locked=True))
    drop_stored_result(old_rid, card_id, AGENT_ITEMS,
                       fingerprint="0" * 64)
    drop_request(new_rid, snapshot(card_id, URLS, detail_locked=False))

    calls = []

    def runner(prompt_file):
        calls.append(prompt_file)
        with open(prompt_file, encoding="utf-8") as f:
            doc = json.load(f)
        rid = doc["batch"][0]["request_id"]
        return True, json.dumps({rid: []}), ""

    summary = hx.run_once(runner=runner)
    assert len(calls) == 1
    assert summary["invocations"] == 1
    assert summary["done"] == 1


def test_compose_missing_fingerprint_runs_agent(monkeypatch, tmp_path):
    """(c2) pre-fingerprint result (no key): normal path, agent invoked."""
    use_dirs(monkeypatch, tmp_path)
    card_id = "900108"
    old_rid = card_id + "-oldhash1234"
    new_rid = card_id + "-newhash5678"
    drop_request(old_rid, snapshot(card_id, URLS, detail_locked=True))
    drop_stored_result(old_rid, card_id, AGENT_ITEMS, fingerprint=None)
    drop_request(new_rid, snapshot(card_id, URLS, detail_locked=False))

    calls = []

    def runner(prompt_file):
        calls.append(prompt_file)
        with open(prompt_file, encoding="utf-8") as f:
            doc = json.load(f)
        rid = doc["batch"][0]["request_id"]
        return True, json.dumps({rid: []}), ""

    summary = hx.run_once(runner=runner)
    assert len(calls) == 1
    assert summary["invocations"] == 1
    assert summary["done"] == 1
