"""Download daily prices from Tiingo, store them locally and check them."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pandas as pd
import requests

URL = "https://api.tiingo.com/tiingo/daily/{ticker}/prices"
COLUMNS = ["close", "adjClose", "divCash", "splitFactor"]
START = "1993-01-01"

MAX_DAILY_MOVE = 0.25
ADJUSTMENT_TOLERANCE = 0.002


class DataError(Exception):
    """Prices are missing or not good enough to test on."""


def download(tickers, data_dir: Path, token: str | None = None, session=None) -> None:
    token = token or os.environ.get("TIINGO_API_KEY")
    if not token:
        raise DataError("Set TIINGO_API_KEY to your Tiingo API token.")
    session = session or requests.Session()
    data_dir.mkdir(parents=True, exist_ok=True)
    for ticker in tickers:
        response = session.get(
            URL.format(ticker=ticker),
            params={"startDate": START, "format": "json"},
            headers={"Authorization": f"Token {token}"},
            timeout=60,
        )
        if response.status_code in (401, 403):
            raise DataError("Tiingo refused the API token. Check it at tiingo.com.")
        response.raise_for_status()
        rows = response.json()
        if not rows:
            raise DataError(f"{ticker}: Tiingo returned no prices")
        frame = pd.DataFrame(rows)
        frame["date"] = pd.to_datetime(frame["date"], utc=True).dt.strftime("%Y-%m-%d")
        frame.set_index("date")[COLUMNS].to_csv(data_dir / f"{ticker}.csv")


def load(tickers, data_dir: Path) -> dict[str, pd.DataFrame]:
    frames = {}
    for ticker in tickers:
        path = data_dir / f"{ticker}.csv"
        if not path.exists():
            raise DataError(f"{path} not found. Run 'algotrader download' first.")
        frames[ticker] = pd.read_csv(path, index_col="date", parse_dates=True)
    return frames


def fingerprint(tickers, data_dir: Path) -> str:
    """Short hash of the price files, so a result can be tied to its data."""
    digest = hashlib.sha256()
    for ticker in sorted(tickers):
        digest.update(ticker.encode())
        digest.update((data_dir / f"{ticker}.csv").read_bytes())
    return digest.hexdigest()[:12]


def find_problems(frames: dict[str, pd.DataFrame], calendar: str = "SPY") -> list[str]:
    """Return every problem found. The trading calendar is taken from one ticker's dates."""
    problems = []
    days = frames[calendar].index
    last_day = max(frame.index[-1] for frame in frames.values())
    for ticker, frame in frames.items():
        if not frame.index.is_monotonic_increasing or frame.index.has_duplicates:
            problems.append(f"{ticker}: dates are duplicated or out of order")
            continue
        if frame[COLUMNS].isna().any().any():
            problems.append(f"{ticker}: has blank values")
        if (frame[["close", "adjClose"]] <= 0).any().any():
            problems.append(f"{ticker}: has zero or negative prices")
            continue
        if frame.index[-1] != last_day:
            problems.append(f"{ticker}: ends {frame.index[-1].date()}, others {last_day.date()}")

        expected = days[(days >= frame.index[0]) & (days <= frame.index[-1])]
        for label, dates in (
            ("missing", expected.difference(frame.index)),
            ("unexpected", frame.index.difference(expected)),
        ):
            if len(dates):
                problems.append(f"{ticker}: {len(dates)} {label} days, first {dates[0].date()}")

        adjusted = frame["adjClose"].pct_change()
        for day, move in adjusted[adjusted.abs() > MAX_DAILY_MOVE].items():
            problems.append(f"{ticker}: moved {move:.1%} on {day.date()}")

        # Rebuild each day's return from the raw price, split and dividend.
        rebuilt = (frame["close"] * frame["splitFactor"] + frame["divCash"]) / frame[
            "close"
        ].shift() - 1
        gap = (rebuilt - adjusted).abs()
        for day in gap[gap > ADJUSTMENT_TOLERANCE].index:
            problems.append(f"{ticker}: dividend or split adjustment looks wrong on {day.date()}")
    return problems


def adjusted_closes(frames: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return pd.DataFrame({ticker: frame["adjClose"] for ticker, frame in frames.items()})
