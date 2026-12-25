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
    **options,
)
def record():
    from algotrader import kalshi_live

    started = DATA / "started.txt"
    if not started.exists():
        started.write_text(str(int(time.time())))
        volume.commit()
    finish = int(started.read_text()) + DAYS * 86400
    until = min((time.time() // SHIFT + 1) * SHIFT + OVERLAP, finish)

    switch = DATA / "OFF"
    off = switch.exists()

    def publish() -> None:
        nonlocal off
        volume.commit()
        volume.reload()
        off = switch.exists()

    key_id, key = _login()
    asyncio.run(kalshi_live.record(key_id, key, DATA / "raw", until, publish, lambda: off))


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
