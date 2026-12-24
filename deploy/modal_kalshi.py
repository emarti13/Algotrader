"""Kalshi Bitcoin price test, on Modal. Reads public prices and never places an order.

ALGOTRADER_REF=<commit> modal run --detach deploy/modal_kalshi.py::download
ALGOTRADER_REF=<commit> modal run deploy/modal_kalshi.py::test

Kalshi's API agreement allows keeping its data only to support your own trading there, so the prices
stay in the Modal volume and never enter this repository.
"""

import os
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
    timeout=3 * 3600,
    **options,
)
def download():
    from algotrader import kalshi

    kalshi.download(DATA)


@app.function(timeout=1200, memory=4096, **options)
def test():
    from algotrader import kalshi

    return kalshi.run(DATA)
