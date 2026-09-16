"""Stage 4 relay tests: snapshot -> echo + relay-dir drop (Stage-2 compat).

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests
"""

import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from server import (  # noqa: E402
    BridgeConfig,
    compute_request_id,
    run_server,
    write_relay_file,
)
from websockets.asyncio.client import connect  # noqa: E402

TEST_TOKEN = "test-token-not-a-secret"
BASE_PORT = 19765


def make_config(port, **kwargs):
    params = dict(token=TEST_TOKEN, port=port,
                  send_timeout=5.0, max_message_bytes=2000000,
                  allowed_origins=[], allow_missing_origin=True,
                  relay_dir="/tmp/relay-probe-%d" % port)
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


def test_request_id_stable_per_content():
    payload = {"card_id": "900001", "fields": []}
    assert compute_request_id(payload) == compute_request_id(payload)
    assert compute_request_id(payload).startswith("900001-")
    other = {"card_id": "900001", "fields": [{"a": 1}]}
    assert compute_request_id(other) != compute_request_id(payload)
    assert compute_request_id({"x": 1}).startswith("nocard-")


def test_write_relay_file_roundtrip(tmp_path):
    path = write_relay_file(str(tmp_path), "900001-abc123",
                            {"card_id": "900001"}, "2026-01-01T00:00:00")
    assert path is not None
    with open(path, encoding="utf-8") as f:
        envelope = json.load(f)
    assert envelope["request_id"] == "900001-abc123"
    assert envelope["payload"] == {"card_id": "900001"}


def test_write_relay_file_fail_open_on_bad_dir():
    # A relay failure must never raise into the echo path.
    result = write_relay_file("/proc/cannot-write-here/relay",
                              "900001-abc123", {"card_id": "1"}, "t")
    assert result is None


def test_snapshot_echoes_and_drops_relay(tmp_path):
    payload = {"card_id": "900001", "fields": [{"field_id": "NAME"}]}
    relay_dir = str(tmp_path / "requests")

    async def client(port, config):
        async with connect("ws://127.0.0.1:%d/" % port) as ws:
            await ws.send(json.dumps({"type": "snapshot",
                                      "token": TEST_TOKEN,
                                      "payload": payload}))
            raw = await asyncio.wait_for(ws.recv(), timeout=5)
            return json.loads(raw)

    reply = run_coro(client, BASE_PORT, relay_dir=relay_dir)
    # Stage-2 compat: echo shape intact, request_id is purely additive.
    assert reply["type"] == "echo"
    assert reply["payload"] == payload
    assert "received_at" in reply
    assert reply["request_id"] == compute_request_id(payload)
    relay_path = os.path.join(relay_dir, reply["request_id"] + ".json")
    assert os.path.isfile(relay_path)
    with open(relay_path, encoding="utf-8") as f:
        envelope = json.load(f)
    assert envelope["payload"] == payload


def test_resend_same_snapshot_same_request_id(tmp_path):
    payload = {"card_id": "900001", "fields": []}
    relay_dir = str(tmp_path / "requests")

    async def client(port, config):
        ids = []
        for _ in range(2):
            async with connect("ws://127.0.0.1:%d/" % port) as ws:
                await ws.send(json.dumps({"type": "snapshot",
                                          "token": TEST_TOKEN,
                                          "payload": payload}))
                raw = await asyncio.wait_for(ws.recv(), timeout=5)
                ids.append(json.loads(raw)["request_id"])
        return ids

    ids = run_coro(client, BASE_PORT + 1, relay_dir=relay_dir)
    assert ids[0] == ids[1]
    assert len(os.listdir(relay_dir)) == 1
