import asyncio
import base64
import json
import time

import pytest
import websockets
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa

from algotrader import kalshi_live as live


def pem(key):
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


@pytest.mark.parametrize("damage", [str, lambda t: t.replace("\n", " "), lambda t: repr(t)])
def test_key_survives_pasting(damage):
    key = ed25519.Ed25519PrivateKey.generate()
    loaded = live.load_key(damage(pem(key)))
    assert loaded.public_key() == key.public_key()


def test_key_without_its_first_line_is_refused():
    with pytest.raises(ValueError, match="BEGIN"):
        live.load_key("abc")


def test_signatures_match_the_public_key():
    message = b"1700000000000GET/trade-api/ws/v2"
    for key in (ed25519.Ed25519PrivateKey.generate(), rsa.generate_private_key(65537, 2048)):
        sent = live.headers("id", key, live.SOCKET_PATH, 1700000000000)
        signature = base64.b64decode(sent["KALSHI-ACCESS-SIGNATURE"])
        if isinstance(key, rsa.RSAPrivateKey):
            pss = padding.PSS(padding.MGF1(hashes.SHA256()), 32)
            key.public_key().verify(signature, message, pss, hashes.SHA256())
        else:
            key.public_key().verify(signature, message)


@pytest.mark.parametrize(
    "scopes, safe",
    [(["read"], True), (["read", "write"], False), (["read", "write::trade"], False), ([], False)],
)
def test_a_key_that_can_trade_needs_acceptance(monkeypatch, scopes, safe):
    class Reply:
        def raise_for_status(self): ...

        def json(self):
            other = {"api_key_id": "other", "scopes": ["read", "write"]}
            return {"api_keys": [other, {"api_key_id": "mine", "scopes": scopes}]}

    monkeypatch.setattr(live.requests, "get", lambda *a, **k: Reply())
    key = ed25519.Ed25519PrivateKey.generate()
    if safe:
        live.check_key("mine", key)
    else:
        with pytest.raises(live.UnsafeKey):
            live.check_key("mine", key)
        if scopes:
            live.check_key("mine", key, accept_full_access=True)


def snapshot(seq, yes, no, ticker="A"):
    body = {"market_ticker": ticker, "yes_dollars_fp": yes, "no_dollars_fp": no}
    return {"type": "orderbook_snapshot", "sid": 1, "seq": seq, "msg": body}


def delta(seq, side, price, size, ticker="A"):
    body = {"market_ticker": ticker, "side": side, "price_dollars": price, "delta_fp": size}
    return {"type": "orderbook_delta", "sid": 1, "seq": seq, "sending_ts_ms": 1, "msg": body}


def test_order_book_follows_changes():
    book = live.Book()
    book.apply(snapshot(1, [["0.4000", "5.00"], ["0.3000", "9.00"]], [["0.5500", "2.00"]]))
    assert book.best() == (0.40, 0.45)
    book.apply(delta(2, "yes", "0.4000", "-5.00"))
    book.apply(delta(3, "no", "0.6000", "1.50"))
    assert book.best() == (0.30, 0.40)
    with pytest.raises(live.Gap):
        book.apply(delta(4, "yes", "0.3000", "-10.00"))


def test_a_skipped_number_is_noticed_but_answers_to_commands_are_not():
    checker = live.Checker()
    checker.see(snapshot(1, [], []))
    checker.see({"type": "ok", "sid": 1, "seq": 1})
    checker.see(delta(2, "yes", "0.1", "1"))
    with pytest.raises(live.Gap):
        checker.see(delta(4, "yes", "0.1", "1"))


def test_records_reconnects_after_a_gap_and_follows_new_contracts(monkeypatch, tmp_path):
    connections, commands = [], []

    async def kalshi(socket):
        connections.append(socket.request.headers["KALSHI-ACCESS-KEY"])
        for _ in range(2):
            command = json.loads(await socket.recv())
            commands.append(command)
            for channel in command["params"]["channels"]:
                sid = {"orderbook_delta": 1, "trade": 2}.get(channel, 3)
                msg = {"channel": channel, "sid": sid}
                await socket.send(json.dumps({"type": "subscribed", "msg": msg}))
        await socket.send(json.dumps(snapshot(1, [["0.4", "5"]], [["0.5", "5"]])) + "\n")
        await socket.send(json.dumps(delta(3 if len(connections) == 1 else 2, "yes", "0.41", "1")))
        async for raw in socket:
            commands.append(json.loads(raw))

    real_sleep = asyncio.sleep
    monkeypatch.setattr(live.asyncio, "sleep", lambda s: real_sleep(min(s, 0.05)))
    lists = iter([["A"], ["A"]])
    monkeypatch.setattr(live, "current_tickers", lambda: next(lists, ["A", "B"]))

    async def go():
        async with websockets.serve(kalshi, "localhost", 0) as server:
            port = server.sockets[0].getsockname()[1]
            monkeypatch.setattr(live, "SOCKET", f"ws://localhost:{port}")
            key = ed25519.Ed25519PrivateKey.generate()
            await live.record("me", key, tmp_path, time.time() + 1.5)

    monkeypatch.setattr(live, "SILENCE", 1.0)
    asyncio.run(go())
    report = live.summarize(list(tmp_path.rglob("*.gz")))
    assert connections[:2] == ["me", "me"]
    assert "jumped from 1 to 3" in report["breaks"][0]
    assert report["book updates checked"] >= 4
    assert report["book updates with bid at or above ask"] == 0
    added = [c["params"] for c in commands if c["cmd"] == "update_subscription"]
    assert {p["sids"][0] for p in added} == {1, 2}
    assert all(p["market_tickers"] == ["B"] and p["action"] == "add_markets" for p in added)


def test_files_are_complete_when_published(tmp_path):
    seen = []
    writer = live.Writer(tmp_path, lambda: seen.append(len(list(tmp_path.rglob("*.gz")))))
    writer.add(live.note("connected", tickers=["A"]))
    writer.add(live.wrap(json.dumps(snapshot(1, [], []))))
    first = writer.detach()
    writer.add(live.note("connected", tickers=["A"]))
    writer.finish(first)
    writer.finish(writer.detach())
    assert seen == [1, 2]
    rows = [row for path in sorted(tmp_path.rglob("*.gz")) for row in live.read(path)]
    assert [("event" in r) for r in rows] == [True, False, True]


def test_a_second_recorder_stands_down_only_within_the_same_shift():
    shift, now = 21600, 21600 * 10 + 5000
    beat = {"id": "other", "started": now - 1000, "at": now - 100}
    assert live.taken(beat, "me", now, shift)
    assert not live.taken(beat, "other", now, shift)  # its own restart
    assert not live.taken({**beat, "at": now - 900}, "me", now, shift)  # it went quiet
    assert not live.taken({**beat, "started": now - 9000}, "me", now, shift)  # last shift's
    assert not live.taken(None, "me", now, shift)
    assert not live.fresh(None, now)
