"""Record Kalshi's live 15-minute Bitcoin contracts: order book, trades and the settlement index.

This only listens: it has no code that places orders. It refuses a key that can trade or move money
unless the caller accepts one. Every message is kept as Kalshi sent it, with the time it arrived.
"""

import asyncio
import base64
import gzip
import json
import re
import shutil
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

import requests
import websockets
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding

API = "https://external-api.kalshi.com"
SOCKET = "wss://external-api-ws.kalshi.com/trade-api/ws/v2"
SOCKET_PATH = "/trade-api/ws/v2"
SERIES = "KXBTC15M"
AHEAD = 1500  # seconds: also follow the next contract, so its first moment is recorded
ROTATE = 300  # seconds of messages in one file
SILENCE = 20  # the index ticks several times a second, so this much quiet means a dead connection


class UnsafeKey(Exception):
    """The key can do more than read."""


class Gap(Exception):
    """A message is missing, so the order book can no longer be trusted."""


# --- login --------------------------------------------------------------------------------------


def load_key(text: str):
    """Read a private key even if its line breaks were lost when it was pasted into a form."""
    text = text.strip().strip("\"'").replace("\\n", "\n")
    match = re.search(r"-----BEGIN ([A-Z ]+)-----(.*?)-----END \1-----", text, re.DOTALL)
    if not match:
        raise ValueError("The private key must include its BEGIN and END lines")
    body = "".join(match[2].split())
    lines = [body[i : i + 64] for i in range(0, len(body), 64)]
    pem = "\n".join([f"-----BEGIN {match[1]}-----", *lines, f"-----END {match[1]}-----", ""])
    return serialization.load_pem_private_key(pem.encode(), password=None)


def headers(key_id: str, key, path: str, now_ms: int | None = None) -> dict[str, str]:
    stamp = str(now_ms if now_ms is not None else time.time_ns() // 1_000_000)
    message = f"{stamp}GET{path}".encode()
    if isinstance(key, ed25519.Ed25519PrivateKey):
        signature = key.sign(message)
    else:
        pss = padding.PSS(padding.MGF1(hashes.SHA256()), padding.PSS.DIGEST_LENGTH)
        signature = key.sign(message, pss, hashes.SHA256())
    return {
        "KALSHI-ACCESS-KEY": key_id,
        "KALSHI-ACCESS-TIMESTAMP": stamp,
        "KALSHI-ACCESS-SIGNATURE": base64.b64encode(signature).decode(),
    }


def check_key(key_id: str, key, accept_full_access: bool = False) -> None:
    path = "/trade-api/v2/api_keys"
    reply = requests.get(API + path, headers=headers(key_id, key, path), timeout=30)
    reply.raise_for_status()
    scopes = [k["scopes"] for k in reply.json()["api_keys"] if k["api_key_id"] == key_id]
    if len(scopes) != 1 or not scopes[0]:
        raise UnsafeKey("Kalshi did not say what this key may do")
    reads_only = all(scope.split("::")[0] == "read" for scope in scopes[0])
    if not reads_only and not accept_full_access:
        raise UnsafeKey("This key can trade or move money. Make a read-only key instead")


# --- which contracts ----------------------------------------------------------------------------


def current_tickers(now: float | None = None) -> list[str]:
    """The running contract and the ones that open soon."""
    now = int(time.time() if now is None else now)
    reply = requests.get(
        f"{API}/trade-api/v2/markets",
        params={"series_ticker": SERIES, "min_close_ts": now, "max_close_ts": now + 900 + AHEAD},
        timeout=30,
    )
    reply.raise_for_status()
    markets = sorted(reply.json()["markets"], key=lambda m: m["close_time"])
    return [m["ticker"] for m in markets]


# --- files --------------------------------------------------------------------------------------


class Writer:
    """Compressed files of a few minutes each, handed over only once they are complete."""

    def __init__(self, folder: Path, publish: Callable[[], None] = lambda: None):
        self.folder, self.publish = Path(folder), publish
        self.scratch = Path(tempfile.mkdtemp())
        # Every file carries the start of its run, because two runs overlap for a minute.
        self.run = time.strftime("%Y%m%d/%H%M%S", time.gmtime())
        self.file, self.path, self.opened = None, None, 0.0

    def add(self, line: str) -> None:
        if self.file is None:
            self.opened = time.time()
            self.path = Path(f"{self.run}-{time.time_ns()}.jsonl.gz")
            self.file = gzip.open(self.scratch / self.path.name, "wt", compresslevel=5)  # noqa: SIM115
        self.file.write(line + "\n")

    def due(self) -> bool:
        return self.file is not None and time.time() - self.opened >= ROTATE

    def detach(self) -> tuple | None:
        """Give up the current file so that the next message starts a new one."""
        if self.file is None:
            return None
        done, self.file = (self.file, self.path), None
        return done

    def finish(self, done: tuple | None) -> None:
        if done is None:
            return
        file, path = done
        file.close()
        target = self.folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(self.scratch / path.name, target)
        self.publish()


# --- recording ----------------------------------------------------------------------------------


class Checker:
    """Notices missing messages: each subscription numbers its own from 1."""

    def __init__(self):
        self.last: dict[int, int] = {}

    def see(self, message: dict) -> None:
        sid, seq = message.get("sid"), message.get("seq")
        if sid is None or seq is None:
            return
        before = self.last.get(sid)
        self.last[sid] = seq
        if message["type"] == "ok":  # the answer to a command, which may repeat a number
            return
        if before is not None and seq != before + 1:
            raise Gap(f"subscription {sid} jumped from {before} to {seq}")


def note(event: str, **more) -> str:
    return json.dumps({"at": time.time_ns(), "event": event, **more})


def wrap(raw: str) -> str:
    # Kalshi ends messages with a line break. JSON text never holds a bare one, so none is lost.
    return f'{{"at":{time.time_ns()},"m":{raw.replace(chr(10), "")}}}'


async def _follow(socket, sids: dict[str, int], known: set[str]) -> None:
    """Add each new contract shortly before it opens."""
    command = 10
    while True:
        await asyncio.sleep(60)
        try:
            tickers = await asyncio.to_thread(current_tickers)
        except (requests.RequestException, KeyError, ValueError):
            continue  # the next contract is known 25 minutes ahead, so there is time to retry
        new = [t for t in tickers if t not in known]
        if not new or not {"orderbook_delta", "trade"} <= sids.keys():
            continue
        for channel in ("orderbook_delta", "trade"):
            command += 1
            params = {"sids": [sids[channel]], "market_tickers": new, "action": "add_markets"}
            await socket.send(
                json.dumps({"id": command, "cmd": "update_subscription", "params": params})
            )
        known.update(new)


async def _session(key_id: str, key, writer: Writer, until: float, stop: Callable[[], bool]):
    tickers = await asyncio.to_thread(current_tickers)
    login = headers(key_id, key, SOCKET_PATH)
    async with websockets.connect(
        SOCKET, additional_headers=login, max_size=None, max_queue=4096
    ) as socket:
        writer.add(note("connected", tickers=tickers))
        for number, params in enumerate(
            (
                {"channels": ["orderbook_delta", "trade"], "market_tickers": tickers},
                {"channels": ["cfbenchmarks_value_5hz"], "index_ids": ["BRTI"]},
            ),
            start=1,
        ):
            await socket.send(json.dumps({"id": number, "cmd": "subscribe", "params": params}))
        sids: dict[str, int] = {}
        checker, saving = Checker(), None
        follower = asyncio.create_task(_follow(socket, sids, set(tickers)))
        try:
            while time.time() < until:
                raw = await asyncio.wait_for(socket.recv(), SILENCE)
                writer.add(wrap(raw))
                message = json.loads(raw)
                if message["type"] == "subscribed":
                    sids[message["msg"]["channel"]] = message["msg"]["sid"]
                elif message["type"] == "error":
                    raise RuntimeError(f"Kalshi answered with an error: {message.get('msg')}")
                checker.see(message)
                if follower.done():
                    follower.result()  # raises what went wrong
                if writer.due() and (saving is None or saving.done()):
                    if saving:
                        saving.result()
                    saving = asyncio.create_task(asyncio.to_thread(writer.finish, writer.detach()))
                    if stop():
                        return
        finally:
            follower.cancel()
            if saving:
                await saving


async def record(
    key_id: str,
    key,
    folder: Path,
    until: float,
    publish: Callable[[], None] = lambda: None,
    stop: Callable[[], bool] = lambda: False,
) -> None:
    """Record until the given time, reconnecting after any fault and noting each break."""
    writer, wait = Writer(folder, publish), 1
    try:
        while time.time() < until and not stop():
            started = time.time()
            try:
                await _session(key_id, key, writer, until, stop)
            except (
                Gap,
                RuntimeError,
                OSError,
                TimeoutError,
                requests.RequestException,
                websockets.WebSocketException,
            ) as fault:
                writer.add(note("broken", why=f"{type(fault).__name__}: {fault}"[:300]))
                print(f"reconnecting after {type(fault).__name__}: {fault}", flush=True)
                wait = 1 if time.time() - started > 60 else min(wait * 2, 60)
                await asyncio.sleep(wait)
    finally:
        writer.finish(writer.detach())


# --- who is recording ---------------------------------------------------------------------------

STALE = 420  # seconds: a recorder signs in at its start and with every file, so about every 300


def fresh(beat: dict | None, now: float) -> bool:
    return beat is not None and now - beat["at"] < STALE


def taken(beat: dict | None, me: str, now: float, shift: int) -> bool:
    """Is another recorder already covering the current shift? One from the last shift may overlap."""
    return fresh(beat, now) and beat["id"] != me and beat["started"] // shift == now // shift


# --- reading back -------------------------------------------------------------------------------


class Book:
    """Contracts waiting at each price. Prices are dollars as Kalshi writes them."""

    def __init__(self):
        self.sides: dict[str, dict[str, float]] = {"yes": {}, "no": {}}

    def apply(self, message: dict) -> None:
        body = message["msg"]
        if message["type"] == "orderbook_snapshot":
            for side in self.sides:
                levels = body.get(f"{side}_dollars_fp") or []
                self.sides[side] = {price: float(size) for price, size in levels}
        elif message["type"] == "orderbook_delta":
            levels, price = self.sides[body["side"]], body["price_dollars"]
            size = round(levels.get(price, 0.0) + float(body["delta_fp"]), 2)
            if size < 0:
                raise Gap(f"{size} contracts at {price}")
            if size:
                levels[price] = size
            else:
                levels.pop(price, None)

    def best(self) -> tuple[float, float]:
        """Best bid and ask for yes. A bid for no at 40 cents is an offer of yes at 60."""
        bid = max(map(float, self.sides["yes"]), default=0.0)
        ask = 1 - max(map(float, self.sides["no"]), default=0.0)
        return bid, round(ask, 4)


def read(path: Path):
    with gzip.open(path, "rt") as file:
        for line in file:
            yield json.loads(line)


def summarize(paths: list[Path]) -> dict:
    """Is the recording complete, and does the rebuilt order book make sense?"""
    counts: dict[str, int] = {}
    books: dict[str, Book] = {}
    breaks, crossed, checked, delays, first, last = [], 0, 0, [], None, None
    for path in sorted(paths):
        for row in read(path):
            first, last = first or row["at"], row["at"]
            if "event" in row:
                if row["event"] == "broken":
                    breaks.append(row["why"])
                if row["event"] == "connected":
                    books = {}
                continue
            message = row["m"]
            kind = message["type"]
            counts[kind] = counts.get(kind, 0) + 1
            if message.get("sending_ts_ms"):
                delays.append(row["at"] / 1e6 - message["sending_ts_ms"])
            if kind in ("orderbook_snapshot", "orderbook_delta"):
                ticker = message["msg"]["market_ticker"]
                if kind == "orderbook_delta" and ticker not in books:
                    continue  # this file starts midway, so wait for the next snapshot
                book = books.setdefault(ticker, Book())
                book.apply(message)
                bid, ask = book.best()
                checked += 1
                crossed += bid >= ask
    delays.sort()
    return {
        "minutes": round((last - first) / 6e10, 1) if first else 0,
        "messages": counts,
        "breaks": breaks,
        "book updates checked": checked,
        "book updates with bid at or above ask": crossed,
        "typical delay in ms": round(delays[len(delays) // 2], 1) if delays else None,
        "megabytes": round(sum(p.stat().st_size for p in paths) / 1e6, 2),
    }
