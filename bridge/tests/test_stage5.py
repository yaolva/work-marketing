"""Stage 5 bridge tests: fill_plan serving + apply_result capture.

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests

Covers the acceptance criteria: apply_result jsonl written; fill_plan
missing -> error reply; locked fields never in the writable plan path.
"""

import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from server import (  # noqa: E402
    BridgeConfig,
    build_apply_lines,
    run_server,
    strip_locked_items,
)
from validator import is_locked  # noqa: E402
from websockets.asyncio.client import connect  # noqa: E402
from websockets.exceptions import ConnectionClosed  # noqa: E402

TEST_TOKEN = "test-token-not-a-secret"
BASE_PORT = 20765


def make_config(port, **kwargs):
    params = dict(token=TEST_TOKEN, port=port,
                   send_timeout=5.0, max_message_bytes=2000000,
                   allowed_origins=[], allow_missing_origin=True,
                   relay_dir="/tmp/stage5-relay-%d" % port,
                   results_dir="/tmp/stage5-results-%d" % port,
                   corrections_dir="/tmp/stage5-corrections-%d" % port)
    params.update(kwargs)
    return BridgeConfig(**params)


def run_coro(coro_factory, port, **config_kwargs):
    async def scenario():
        config = make_config(port, **config_kwargs)
        stop = asyncio.Event()
        task = asyncio.create_task(run_server(config, stop_event=stop))
        await asyncio.sleep(0.3)
        try:
            return await coro_factory(port, config)
        finally:
            stop.set()
            await task
    return asyncio.run(scenario())


async def recv_error_with_code(ws):
    raw = await asyncio.wait_for(ws.recv(), timeout=5)
    msg = json.loads(raw)
    assert msg["type"] == "error"
    try:
        await asyncio.wait_for(ws.recv(), timeout=5)
        raise AssertionError("expected connection close after error")
    except ConnectionClosed as exc:
        code = exc.rcvd.code if exc.rcvd else None
        assert code == 1008, "expected close 1008, got %s" % code
    return msg


def write_result(results_dir, card_id="900001", suffix="abc123def456",
                 items=None, category="drills"):
    os.makedirs(results_dir, exist_ok=True)
    doc = {"request_id": "%s-%s" % (card_id, suffix), "card_id": card_id,
           "category": category, "produced_at": "2026-01-01T00:00:00+00:00",
           "fill_plan": {"items": items if items is not None else []}}
    path = os.path.join(results_dir, doc["request_id"] + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False)
    return doc


def good_item(field_id="PROP[31][n0]"):
    return {"field_id": field_id, "value": "13,8",
            "source_url": ["https://maker.example/spec"],
            "confidence": 0.9, "needs_manual_review": False}


def test_snapshot_echo_still_works(tmp_path):
    """Stage-2 compat: the snapshot path is untouched by Stage 5."""
    payload = {"card_id": "900001", "fields": []}

    async def client(port, config):
        async with connect("ws://127.0.0.1:%d/" % port) as ws:
            await ws.send(json.dumps({"type": "snapshot",
                                      "token": TEST_TOKEN,
                                      "payload": payload}))
            raw = await asyncio.wait_for(ws.recv(), timeout=5)
            return json.loads(raw)

    reply = run_coro(client, BASE_PORT,
                     relay_dir=str(tmp_path / "requests"),
                     results_dir=str(tmp_path / "results"),
                     corrections_dir=str(tmp_path / "corrections"))
    assert reply["type"] == "echo"
    assert reply["payload"] == payload


def test_fill_plan_request_returns_items(tmp_path):
    results_dir = str(tmp_path / "results")
    doc = write_result(results_dir, items=[good_item(), good_item("PROP[47][n0]")])

    async def client(port, config):
        async with connect("ws://127.0.0.1:%d/" % port) as ws:
            await ws.send(json.dumps({"type": "fill_plan_request",
                                      "token": TEST_TOKEN,
                                      "card_id": "900001"}))
            raw = await asyncio.wait_for(ws.recv(), timeout=5)
            return json.loads(raw)

    reply = run_coro(client, BASE_PORT + 1, results_dir=results_dir,
                     corrections_dir=str(tmp_path / "corrections"),
                     relay_dir=str(tmp_path / "requests"))
    assert reply["type"] == "fill_plan"
    assert reply["card_id"] == "900001"
    assert reply["request_id"] == doc["request_id"]
    assert reply["category"] == "drills"
    assert len(reply["fill_plan"]["items"]) == 2
    assert reply["stripped_locked"] == []


def test_fill_plan_request_missing_card_is_not_found(tmp_path):
    """Seeded negative: unknown card_id -> error reply, code not_found."""
    results_dir = str(tmp_path / "results")
    os.makedirs(results_dir, exist_ok=True)

    async def client(port, config):
        async with connect("ws://127.0.0.1:%d/" % port) as ws:
            await ws.send(json.dumps({"type": "fill_plan_request",
                                      "token": TEST_TOKEN,
                                      "card_id": "000000"}))
            return await recv_error_with_code(ws)

    msg = run_coro(client, BASE_PORT + 2, results_dir=results_dir,
                   corrections_dir=str(tmp_path / "corrections"),
                   relay_dir=str(tmp_path / "requests"))
    assert msg["code"] == "not_found"


def test_fill_plan_request_bad_shape_rejected(tmp_path):
    async def client(port, config):
        async with connect("ws://127.0.0.1:%d/" % port) as ws:
            await ws.send(json.dumps({"type": "fill_plan_request",
                                      "token": TEST_TOKEN}))
            return await recv_error_with_code(ws)

    msg = run_coro(client, BASE_PORT + 3,
                   results_dir=str(tmp_path / "results"),
                   corrections_dir=str(tmp_path / "corrections"),
                   relay_dir=str(tmp_path / "requests"))
    assert msg["code"] == "bad_message"


def test_fill_plan_request_wrong_token_rejected(tmp_path):
    async def client(port, config):
        async with connect("ws://127.0.0.1:%d/" % port) as ws:
            await ws.send(json.dumps({"type": "fill_plan_request",
                                      "token": "wrong",
                                      "card_id": "900001"}))
            return await recv_error_with_code(ws)

    msg = run_coro(client, BASE_PORT + 4,
                   results_dir=str(tmp_path / "results"),
                   corrections_dir=str(tmp_path / "corrections"),
                   relay_dir=str(tmp_path / "requests"))
    assert msg["code"] == "bad_token"


def test_fill_plan_strips_locked_items(tmp_path):
    """Locked fields never reach the writable plan reply, even when a
    stored result file still carries them (older pipeline output)."""
    results_dir = str(tmp_path / "results")
    items = [good_item(),
             {"field_id": "NAME", "label": "Название", "value": "Drill",
              "source_url": ["https://maker.example/spec"],
              "confidence": 0.9, "needs_manual_review": False},
             {"field_id": "PROP[104][900001:104]", "label": "Артикул",
              "value": "202367",
              "source_url": ["https://maker.example/spec"],
              "confidence": 0.9, "needs_manual_review": False}]
    write_result(results_dir, items=items)

    async def client(port, config):
        async with connect("ws://127.0.0.1:%d/" % port) as ws:
            await ws.send(json.dumps({"type": "fill_plan_request",
                                      "token": TEST_TOKEN,
                                      "card_id": "900001"}))
            raw = await asyncio.wait_for(ws.recv(), timeout=5)
            return json.loads(raw)

    reply = run_coro(client, BASE_PORT + 5, results_dir=results_dir,
                     corrections_dir=str(tmp_path / "corrections"),
                     relay_dir=str(tmp_path / "requests"))
    assert reply["type"] == "fill_plan"
    served = [item["field_id"] for item in reply["fill_plan"]["items"]]
    assert served == ["PROP[31][n0]"]
    assert sorted(reply["stripped_locked"]) == ["NAME",
                                                "PROP[104][900001:104]"]
    # Defense in depth, asserted on the wire reply itself.
    for item in reply["fill_plan"]["items"]:
        assert not is_locked(item["field_id"], item.get("label", "")), \
            "locked field leaked into fill_plan reply: %r" % item


def test_strip_locked_items_unit():
    kept, stripped = strip_locked_items([
        good_item(), {"field_id": "CODE", "value": "x"},
        {"field_id": "CML2_BAR_CODE", "value": "y"}, "not-a-dict"])
    assert [item["field_id"] for item in kept] == ["PROP[31][n0]"]
    assert stripped == ["CODE", "CML2_BAR_CODE"]


def test_build_apply_lines_shape():
    lines = build_apply_lines("900001", {
        "card_id": "900001", "category": "drills",
        "approved": ["PROP[31][n0]"], "rejected": ["PROP[47][n0]"],
        "user_corrections": [{"field_id": "PROP[32][n0]",
                              "proposed": "X", "final": "Y"}]}, "STAMP")
    assert [(line["field_id"], line["event"]) for line in lines] == [
        ("PROP[31][n0]", "approved"), ("PROP[47][n0]", "rejected"),
        ("PROP[32][n0]", "corrected")]
    assert all(line["timestamp"] == "STAMP" and line["card_id"] == "900001"
               for line in lines)
    assert lines[2]["proposed"] == "X" and lines[2]["final"] == "Y"
    assert lines[0]["proposed"] is None and lines[0]["final"] is None


def test_apply_result_appends_jsonl(tmp_path):
    """Seeded positive: approved/rejected/corrected land as jsonl lines."""
    corrections_dir = str(tmp_path / "corrections")
    payload = {"card_id": "900001", "category": "drills",
               "approved": ["PROP[31][n0]"],
               "rejected": ["PROP[47][n0]"],
               "user_corrections": [{"field_id": "PROP[32][n0]",
                                     "proposed": "X", "final": "Y"}]}

    async def client(port, config):
        async with connect("ws://127.0.0.1:%d/" % port) as ws:
            await ws.send(json.dumps({"type": "apply_result",
                                      "token": TEST_TOKEN,
                                      "payload": payload}))
            raw = await asyncio.wait_for(ws.recv(), timeout=5)
            return json.loads(raw)

    reply = run_coro(client, BASE_PORT + 6, corrections_dir=corrections_dir,
                     results_dir=str(tmp_path / "results"),
                     relay_dir=str(tmp_path / "requests"))
    assert reply["type"] == "apply_result_ack"
    assert reply["card_id"] == "900001"
    assert reply["written"] == 3
    assert reply["path"] == "drills.jsonl"
    lines = []
    with open(os.path.join(corrections_dir, "drills.jsonl"),
              encoding="utf-8") as f:
        for raw in f:
            if raw.strip():
                lines.append(json.loads(raw))
    assert len(lines) == 3
    by_field = {line["field_id"]: line for line in lines}
    assert by_field["PROP[31][n0]"]["event"] == "approved"
    assert by_field["PROP[47][n0]"]["event"] == "rejected"
    assert by_field["PROP[32][n0]"]["event"] == "corrected"
    assert by_field["PROP[32][n0]"]["proposed"] == "X"
    assert by_field["PROP[32][n0]"]["final"] == "Y"
    for line in lines:
        assert line["card_id"] == "900001"
        assert line["timestamp"]
        assert set(line) == {"timestamp", "card_id", "field_id", "event",
                             "proposed", "final"}


def test_apply_result_appends_to_existing_file(tmp_path):
    corrections_dir = str(tmp_path / "corrections")
    os.makedirs(corrections_dir, exist_ok=True)
    with open(os.path.join(corrections_dir, "drills.jsonl"), "w",
              encoding="utf-8") as f:
        f.write(json.dumps({"timestamp": "OLD", "card_id": "1",
                            "field_id": "F", "event": "approved",
                            "proposed": None, "final": None}) + "\n")
    payload = {"card_id": "900002", "category": "drills",
               "approved": ["PROP[31][n0]"], "rejected": [],
               "user_corrections": []}

    async def client(port, config):
        async with connect("ws://127.0.0.1:%d/" % port) as ws:
            await ws.send(json.dumps({"type": "apply_result",
                                      "token": TEST_TOKEN,
                                      "payload": payload}))
            raw = await asyncio.wait_for(ws.recv(), timeout=5)
            return json.loads(raw)

    reply = run_coro(client, BASE_PORT + 7, corrections_dir=corrections_dir,
                     results_dir=str(tmp_path / "results"),
                     relay_dir=str(tmp_path / "requests"))
    assert reply["written"] == 1
    with open(os.path.join(corrections_dir, "drills.jsonl"),
              encoding="utf-8") as f:
        rows = [json.loads(raw) for raw in f if raw.strip()]
    assert len(rows) == 2
    assert rows[0]["timestamp"] == "OLD"
    assert rows[1]["card_id"] == "900002"


def test_apply_result_bad_shape_rejected(tmp_path):
    async def client(port, config):
        async with connect("ws://127.0.0.1:%d/" % port) as ws:
            await ws.send(json.dumps({"type": "apply_result",
                                      "token": TEST_TOKEN,
                                      "payload": {"category": "drills"}}))
            return await recv_error_with_code(ws)

    msg = run_coro(client, BASE_PORT + 8,
                   corrections_dir=str(tmp_path / "corrections"),
                   results_dir=str(tmp_path / "results"),
                   relay_dir=str(tmp_path / "requests"))
    assert msg["code"] == "bad_message"
