"""Owner reference URL tests: sanitize + batch/prompt plumb-through.

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests
No network: `opencode run` is replaced by stub runners.
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import host_executor as hx  # noqa: E402
from server import compute_request_id, write_relay_file  # noqa: E402

PROFILE = {
    "fields": [
        {"name": "Diameter (mm)", "code": "PROP[31]",
         "value_type": "number", "examples": ["13,8"]},
    ],
}


def snapshot_with_owner(owner_value):
    snap = {"card_id": "900010", "fields": [
        {"label": "Diameter (mm):", "field_id": "PROP[31][n0]",
         "type": "text", "options": None, "value": "",
         "locked": False},
    ]}
    if owner_value != "ABSENT":
        snap["owner_source_urls"] = owner_value
    return snap


def test_sanitize_keeps_http_only():
    raw = ["https://maker.example/p1", "http://shop.example/p2",
           "ftp://files.example/p", "javascript:alert(1)",
           "notaurl", "", None, 42,
           "  https://maker.example/p3  "]
    assert hx.sanitize_owner_urls(raw) == [
        "https://maker.example/p1", "http://shop.example/p2",
        "https://maker.example/p3"]


def test_sanitize_caps_count_and_length():
    raw = ["https://maker.example/p%d" % i for i in range(15)]
    assert hx.sanitize_owner_urls(raw) == raw[:hx.MAX_OWNER_URLS] == raw[:12]
    long_url = "https://maker.example/" + "x" * 600
    assert hx.sanitize_owner_urls([long_url]) == [
        long_url[:hx.MAX_OWNER_URL_LEN]]
    assert len(hx.sanitize_owner_urls([long_url])[0]) == 500


def test_sanitize_accepts_raw_string_and_absent():
    assert hx.sanitize_owner_urls(
        "https://a.example/1, https://b.example/2\nhttps://c.example/3"
    ) == ["https://a.example/1", "https://b.example/2",
          "https://c.example/3"]
    assert hx.sanitize_owner_urls(None) == []
    assert hx.sanitize_owner_urls({"url": "https://a.example"}) == []
    assert hx.sanitize_owner_urls([]) == []


def test_owner_reference_line_format():
    line = hx.owner_reference_line(["https://maker.example/p1"])
    assert line == ("Owner-provided reference URL(s) for this card "
                    "(trusted primary reference, fetched by you): "
                    "https://maker.example/p1")
    assert hx.owner_reference_line([]).endswith(": none")


def test_build_batch_file_carries_owner_urls_and_prompt_line(tmp_path):
    dest = str(tmp_path / "batch.json")
    hx.build_batch_file(
        [{"request_id": "rid-owner",
          "payload": snapshot_with_owner(
              ["https://maker.example/p1", "ftp://junk.example/x",
               "https://maker.example/p2"])}],
        PROFILE, dest)
    with open(dest, encoding="utf-8") as f:
        doc = json.load(f)
    entry = doc["batch"][0]
    assert entry["owner_source_urls"] == ["https://maker.example/p1",
                                         "https://maker.example/p2"]
    assert "trusted primary reference" in entry["owner_reference"]
    assert "https://maker.example/p1" in entry["owner_reference"]
    assert "https://maker.example/p2" in entry["owner_reference"]
    # Data entries otherwise unchanged.
    assert entry["card_id"] == "900010"
    assert len(entry["fields"]) == 1


def test_build_batch_file_empty_owner_adds_no_keys(tmp_path):
    """Absent/empty owner_source_urls pins today's batch shape exactly."""
    for owner_value in ("ABSENT", [], None):
        dest = str(tmp_path / "batch.json")
        hx.build_batch_file(
            [{"request_id": "rid-plain",
              "payload": snapshot_with_owner(owner_value)}],
            PROFILE, dest)
        with open(dest, encoding="utf-8") as f:
            doc = json.load(f)
        entry = doc["batch"][0]
        assert set(entry.keys()) == {"request_id", "card_id",
                                     "identity", "fields"}


def test_prompt_file_seen_by_agent_carries_owner_line(tmp_path,
                                                        monkeypatch):
    """The batch file the agent actually reads holds the URL line."""
    root = str(tmp_path)
    monkeypatch.setattr(hx, "REQUEST_DIR", os.path.join(root, "requests"))
    monkeypatch.setattr(hx, "RESULT_DIR", os.path.join(root, "results"))
    monkeypatch.setattr(hx, "STATUS_DIR", os.path.join(root, "status"))
    hx.ensure_dirs()
    seen = {}

    def runner(prompt_file):
        with open(prompt_file, encoding="utf-8") as f:
            seen["doc"] = json.load(f)
        return True, json.dumps({"rid-agent": []}), ""

    batch = [{"request_id": "rid-agent",
              "payload": snapshot_with_owner(
                  ["https://maker.example/widget"])}]
    outcomes = hx.process_batch(batch, PROFILE, runner=runner)
    assert outcomes["rid-agent"]["ok"] is True
    entry = seen["doc"]["batch"][0]
    assert entry["owner_source_urls"] == ["https://maker.example/widget"]
    assert "https://maker.example/widget" in entry["owner_reference"]


def test_relay_keeps_owner_urls_verbatim(tmp_path):
    """server.py needs no change: the whole payload (new key included)
    is echoed and relayed verbatim."""
    payload = snapshot_with_owner(["https://maker.example/p1"])
    rid = compute_request_id(payload)
    path = write_relay_file(str(tmp_path), rid, payload,
                            "2026-01-01T00:00:00")
    with open(path, encoding="utf-8") as f:
        envelope = json.load(f)
    assert envelope["payload"]["owner_source_urls"] == [
        "https://maker.example/p1"]
