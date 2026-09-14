"""Smoke tests for the Stage 2 echo bridge (sync wrappers over asyncio).

Run host-side:  python -m pytest bridge/tests -v   (needs requirements.txt)
Run in Docker:  docker compose run --rm bridge python -m pytest /app/tests -v
"""

import asyncio
import json
import os
import sys

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from server import BridgeConfig, run_server  # noqa: E402

TEST_TOKEN = "test-token-not-a-secret"
BASE_PORT = 18765


def make_config(port, **kwargs):
    params = dict(token=TEST_TOKEN, port=port,
                  send_timeout=5.0, max_message_bytes=2000000,
                  allowed_origins=[], allow_missing_origin=True)
    params.update(kwargs)
    return BridgeConfig(**params)


def run_coro(coro_factory, port, **config_kwargs):
    """Start a server on `port`, run the client coroutine, stop the server."""
    async def scenario():
        config = make_config(port, **config_kwargs)
        stop = asyncio.Event()
        task = asyncio.create_task(run_server(config, stop_event=stop))
        await asyncio.sleep(0.3)  # let the listener come up
        try:
            return await coro_factory(port)
        finally:
            stop.set()
            await task
    return asyncio.run(scenario())


async def recv_error_with_code(ws):
    """Server sends {"type":"error",...} then closes with 1008."""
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


def test_echo_roundtrip():
    payload = {"card_id": "286506", "fields": [{"field_id": "NAME",
                                                "value": "probe"}]}

    async def client(port):
        async with connect("ws://127.0.0.1:%d/" % port) as ws:
            await ws.send(json.dumps({"type": "snapshot",
                                      "token": TEST_TOKEN,
                                      "payload": payload}))
            raw = await asyncio.wait_for(ws.recv(), timeout=5)
            return json.loads(raw)

    reply = run_coro(client, BASE_PORT)
    assert reply["type"] == "echo"
    assert reply["payload"] == payload
    assert "received_at" in reply


def test_wrong_token_rejected():
    async def client(port):
        async with connect("ws://127.0.0.1:%d/" % port) as ws:
            await ws.send(json.dumps({"type": "snapshot", "token": "wrong",
                                      "payload": {"a": 1}}))
            return await recv_error_with_code(ws)

    msg = run_coro(client, BASE_PORT + 1)
    assert msg["code"] == "bad_token"


def test_missing_token_rejected():
    async def client(port):
        async with connect("ws://127.0.0.1:%d/" % port) as ws:
            await ws.send(json.dumps({"type": "snapshot",
                                      "payload": {"a": 1}}))
            return await recv_error_with_code(ws)

    msg = run_coro(client, BASE_PORT + 2)
    assert msg["code"] == "bad_token"


def test_unknown_origin_rejected():
    async def client(port):
        async with connect("ws://127.0.0.1:%d/" % port,
                           additional_headers={"Origin":
                                               "https://evil.example"}) as ws:
            return await recv_error_with_code(ws)

    msg = run_coro(client, BASE_PORT + 3)
    assert msg["code"] == "bad_origin"


def test_allowed_origin_passes():
    async def client(port):
        async with connect("ws://127.0.0.1:%d/" % port,
                           additional_headers={"Origin":
                                               "https://admin.example"}) as ws:
            await ws.send(json.dumps({"type": "snapshot",
                                      "token": TEST_TOKEN,
                                      "payload": {"ok": True}}))
            raw = await asyncio.wait_for(ws.recv(), timeout=5)
            return json.loads(raw)

    reply = run_coro(client, BASE_PORT + 4,
                     allowed_origins=["https://admin.example"])
    assert reply["type"] == "echo"
    assert reply["payload"] == {"ok": True}


def test_malformed_json_rejected():
    async def client(port):
        async with connect("ws://127.0.0.1:%d/" % port) as ws:
            await ws.send("this is not json{{{")
            return await recv_error_with_code(ws)

    msg = run_coro(client, BASE_PORT + 5)
    assert msg["code"] == "bad_message"


def test_oversized_message_rejected():
    async def client(port):
        async with connect("ws://127.0.0.1:%d/" % port) as ws:
            big = "x" * 500
            try:
                await ws.send(json.dumps({"type": "snapshot",
                                          "token": TEST_TOKEN,
                                          "payload": {"blob": big}}))
                raw = await asyncio.wait_for(ws.recv(), timeout=5)
                return ("reply", raw)
            except ConnectionClosed as exc:
                return ("closed", exc.rcvd.code if exc.rcvd else None)

    outcome, detail = run_coro(client, BASE_PORT + 6, max_message_bytes=100)
    assert outcome == "closed", "expected close, got reply: %r" % (detail,)
    assert detail == 1009, "expected close 1009 (message too big), got %s" % detail


def test_missing_token_env_fail_closed():
    from server import load_config_from_env
    old = os.environ.pop("BRIDGE_TOKEN", None)
    try:
        with pytest.raises(RuntimeError):
            load_config_from_env()
    finally:
        if old is not None:
            os.environ["BRIDGE_TOKEN"] = old
