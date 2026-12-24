"""Kalshi earnings-call word test, on Modal. Reads public data and never places an order.

ALGOTRADER_REF=<commit> modal run --detach deploy/modal_earnings.py

It downloads whatever is missing, then saves the result. Prices and transcripts stay in the Modal
volume: Kalshi's data may not be shared, and one transcript set is for research use only.
"""

import json
import os
from pathlib import Path

import modal

REF = os.environ.get("ALGOTRADER_REF", "main")
image = (
    modal.Image.debian_slim(python_version="3.13")
    .apt_install("git")
    .pip_install(
        "numpy==2.5.5", "pandas==3.1.2", "requests==2.34.2", "scikit-learn>=1.5", "pyarrow>=16"
    )
    .run_commands(f"pip install --no-deps git+https://github.com/emarti13/algotrader@{REF}")
    .env({"ALGOTRADER_REF": REF})
)
app = modal.App("algotrader-earnings", image=image)
volume = modal.Volume.from_name("algotrader-earnings", create_if_missing=True)
DATA = Path("/data")
options = {"volumes": {str(DATA): volume}, "restrict_modal_access": True}


@app.function(timeout=4 * 3600, memory=4096, **options)
def download():
    from algotrader import earnings

    earnings.download(DATA)
    volume.commit()
    test.spawn()


@app.function(timeout=3600, memory=16384, cpu=8, **options)
def test():
    from algotrader import earnings

    volume.reload()
    result = json.dumps(earnings.run(DATA), indent=1)
    (DATA / "result.json").write_text(result)
    print(result)


@app.local_entrypoint()
def main():
    print(download.spawn().object_id)
