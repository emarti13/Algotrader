"""Kalshi high-temperature test, on Modal. Reads public data and never places an order.

ALGOTRADER_REF=<commit> modal run --detach deploy/modal_weather.py

It downloads whatever is missing, then prints the result. Prices stay in the Modal volume, for the
reason given in `modal_kalshi.py`.
"""

import json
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
app = modal.App("algotrader-weather", image=image)
volume = modal.Volume.from_name("algotrader-weather", create_if_missing=True)
DATA = Path("/data")


@app.function(
    volumes={str(DATA): volume}, restrict_modal_access=True, timeout=5 * 3600, memory=4096
)
def test():
    from algotrader import weather

    weather.download(DATA)
    volume.commit()
    result = json.dumps(weather.run(DATA), indent=1)
    (DATA / "result.json").write_text(result)
    print(result)


@app.local_entrypoint()
def main():
    print(test.spawn().object_id)
