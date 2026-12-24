"""Daily schedule for the paper account, on Modal.

modal deploy deploy/modal_paper.py            start or update the schedule
modal run deploy/modal_paper.py               show today's orders without sending them
modal volume put algotrader-paper /dev/null OFF    switch off
modal volume rm algotrader-paper OFF               switch on again
"""

from pathlib import Path

import modal

SOURCE = Path(__file__).resolve().parents[1] / "src" if modal.is_local() else Path("/root")
STATE = Path("/state")

image = (
    modal.Image.debian_slim(python_version="3.13")
    .pip_install("numpy==2.5.5", "pandas==3.1.2", "requests==2.34.2")
    .add_local_dir(SOURCE / "algotrader", "/root/algotrader", ignore=["**/__pycache__"])
)
app = modal.App("algotrader-paper", image=image)
volume = modal.Volume.from_name("algotrader-paper", create_if_missing=True)
secret = modal.Secret.from_name(
    "algotrader", required_keys=["ALPACA_KEY_ID", "ALPACA_SECRET_KEY", "TIINGO_API_KEY"]
)
options = {
    "volumes": {str(STATE): volume},
    "secrets": [secret],
    "timeout": 600,
    "restrict_modal_access": True,
}


def _run(dry_run: bool) -> None:
    from algotrader.paper import run_from_environment

    # Modal saves changes to the volume by itself when the run ends.
    print(run_from_environment(STATE, STATE / "prices", dry_run))


# Later runs only do what the earlier ones could not, such as after an hourly download limit.
# max_containers stops two from overlapping.
@app.function(
    schedule=modal.Cron("17 10-12 * * 1-5", timezone="America/New_York"),
    max_containers=1,
    **options,
)
def trade():
    _run(dry_run=False)


@app.function(**options)
def preview():
    _run(dry_run=True)


@app.local_entrypoint()
def main():
    preview.remote()
