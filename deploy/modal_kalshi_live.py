"""Record Kalshi's live 15-minute Bitcoin contracts for four weeks, on Modal. Never places an order.

modal run deploy/modal_kalshi_live.py::check      three-minute trial, saves nothing
modal deploy deploy/modal_kalshi_live.py          start recording
modal run deploy/modal_kalshi_live.py::status     how complete the last hour is
modal volume put algotrader-kalshi-live /dev/null OFF    switch off within five minutes
modal volume rm algotrader-kalshi-live OFF               switch on again

Needs a Modal secret named `kalshi` with KALSHI_KEY_ID and KALSHI_PRIVATE_KEY. The owner chose on
December 25, 2026 to use a key with full access. Recording needs only a read-only one.
Kalshi's API agreement allows keeping its data only to support your own trading there, so the
recording stays in the Modal volume and never enters this repository.
"""

import asyncio
import json
import os
import tempfile
import time
from pathlib import Path

import modal

SOURCE = Path(__file__).resolve().parents[1] / "src" if modal.is_local() else Path("/root")
DATA = Path("/data")
DAYS = 28
SHIFT = 6 * 3600  # one run lasts six hours
OVERLAP = 60

image = (
    modal.Image.debian_slim(python_version="3.13")
    .pip_install("requests==2.34.2", "websockets==17.4", "cryptography==50.0.1")
    .add_local_dir(SOURCE / "algotrader", "/root/algotrader", ignore=["**/__pycache__"])
)
app = modal.App("algotrader-kalshi-live", image=image)
volume = modal.Volume.from_name("algotrader-kalshi-live", create_if_missing=True)
secret = modal.Secret.from_name("kalshi", required_keys=["KALSHI_KEY_ID", "KALSHI_PRIVATE_KEY"])
options = {"volumes": {str(DATA): volume}, "restrict_modal_access": True}


def _beat() -> dict | None:
    volume.reload()  # a container that is used again would otherwise see an old copy
    path = DATA / "beat.json"
    return json.loads(path.read_text()) if path.exists() else None


def _finish() -> float:
    return int((DATA / "started.txt").read_text()) + DAYS * 86400


def _login():
    from algotrader import kalshi_live

    key_id = os.environ["KALSHI_KEY_ID"].strip()
    key = kalshi_live.load_key(os.environ["KALSHI_PRIVATE_KEY"])
    kalshi_live.check_key(key_id, key, accept_full_access=True)
    return key_id, key


@app.function(
    schedule=modal.Cron("0 */6 * * *"),
    secrets=[secret],
    timeout=SHIFT + 900,
    retries=modal.Retries(max_retries=10, initial_delay=5.0),
    cpu=0.25,  # about 2,000 messages a second
    memory=512,
    max_containers=3,  # two overlap at a handover, so this only stops a fault from piling up cost
    **options,
)
def record():
    from algotrader import kalshi_live

    started = DATA / "started.txt"
    if not started.exists():
        started.write_text(str(int(time.time())))
        volume.commit()
    me, now = modal.current_function_call_id(), time.time()
    if kalshi_live.taken(_beat(), me, now, SHIFT):
        print("another recorder is already running")
        return
    until = min((now // SHIFT + 1) * SHIFT + OVERLAP, _finish())

    switch = DATA / "OFF"
    off = switch.exists()

    def sign_in() -> None:
        beat = {"id": me, "started": now, "at": time.time()}
        (DATA / "beat.json").write_text(json.dumps(beat))
        volume.commit()

    def publish() -> None:
        nonlocal off
        sign_in()
        volume.reload()
        off = switch.exists()

    key_id, key = _login()
    sign_in()
    asyncio.run(kalshi_live.record(key_id, key, DATA / "raw", until, publish, lambda: off))


# Modal can stop a recorder at any time and once took 98 minutes to restart one. It needs Modal access
# to start a recorder, so it gets no Kalshi key.
@app.function(schedule=modal.Cron("*/5 * * * *"), volumes={str(DATA): volume}, timeout=60)
def watch():
    from algotrader import kalshi_live

    now = time.time()
    if now % SHIFT < 120 or (DATA / "OFF").exists() or now > _finish():
        return  # a new shift starts by itself
    if not kalshi_live.fresh(_beat(), now):
        print("nobody is recording, starting one")
        record.spawn()


@app.function(secrets=[secret], timeout=400, memory=512, restrict_modal_access=True)
def check(seconds: int = 180):
    from algotrader import kalshi_live

    key_id, key = _login()
    with tempfile.TemporaryDirectory() as folder:
        asyncio.run(kalshi_live.record(key_id, key, Path(folder), time.time() + seconds))
        report = kalshi_live.summarize(list(Path(folder).rglob("*.gz")))
    print(json.dumps(report, indent=1))


@app.function(timeout=1800, memory=2048, **options)
def status(hours: float = 1):
    from algotrader import kalshi_live

    since = time.time() - hours * 3600
    paths = [p for p in (DATA / "raw").rglob("*.gz") if p.stat().st_mtime > since]
    print(json.dumps(kalshi_live.summarize(paths), indent=1))
