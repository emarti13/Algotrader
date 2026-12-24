"""Kalshi Bitcoin price test, on Modal. Reads public prices and never places an order.

ALGOTRADER_REF=<commit> modal run --detach deploy/modal_kalshi.py::download
ALGOTRADER_REF=<commit> modal run deploy/modal_kalshi.py::test

Kalshi's API agreement allows keeping its data only to support your own trading there, so the prices
stay in the Modal volume and never enter this repository.
"""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import modal

REF = os.environ.get("ALGOTRADER_REF", "main")
image = (
    modal.Image.debian_slim(python_version="3.13")
    .apt_install("git")
    .pip_install("numpy==2.5.5", "pandas==3.1.2", "requests==2.34.2")
    .run_commands(f"pip install --no-deps git+https://github.com/emarti13/algotrader@{REF}")
    .env({"ALGOTRADER_REF": REF})
)
app = modal.App("algotrader-kalshi", image=image)
volume = modal.Volume.from_name("algotrader-kalshi", create_if_missing=True)
DATA = Path("/data")
options = {"volumes": {str(DATA): volume}, "restrict_modal_access": True}


@app.function(
    secrets=[modal.Secret.from_name("algotrader", required_keys=["TIINGO_API_KEY"])],
    timeout=5 * 3600,
    **options,
)
def download():
    from algotrader import kalshi

    with ThreadPoolExecutor(2) as pool:  # each source has its own speed limit
        jobs = [
            pool.submit(kalshi.download, DATA),
            pool.submit(
                kalshi.download_bitcoin, DATA / "bitcoin", os.environ["TIINGO_API_KEY"].strip()
            ),
        ]
    for job in jobs:
        job.result()


@app.function(timeout=1200, memory=4096, **options)
def test():
    from algotrader import kalshi

    print(json.dumps(kalshi.run(DATA), indent=1))
