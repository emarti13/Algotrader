"""Download daily prices and Treasury bill rates, store them locally and check them."""

from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path

import pandas as pd
import requests

from .config import BITCOIN, TBILL

URL = "https://api.tiingo.com/tiingo/daily/{ticker}/prices"
COLUMNS = ["close", "adjClose", "divCash", "splitFactor"]
START = "1993-01-01"
CRYPTO_URL = "https://api.tiingo.com/tiingo/crypto/prices"
TBILL_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"

MAX_DAILY_MOVE = 0.25
ADJUSTMENT_TOLERANCE = 0.002


class DataError(Exception):
    """Prices are missing or not good enough to test on."""


def download(tickers, data_dir: Path, token: str | None = None, session=None) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    session = session or requests.Session()
    tickers = list(tickers)
    if TBILL in tickers:
        tickers.remove(TBILL)
        response = session.get(TBILL_URL, params={"id": "DTB3", "cosd": START}, timeout=60)
        response.raise_for_status()
        rates = pd.read_csv(io.StringIO(response.text), na_values=".")
        rates.columns = ["date", "rate"]
        rates.dropna().to_csv(data_dir / f"{TBILL}.csv", index=False)

    token = token or os.environ.get("TIINGO_API_KEY")
    if not token:
        raise DataError("Set TIINGO_API_KEY to your Tiingo API token.")
    for ticker in tickers:
        if ticker == BITCOIN:
            rows = _bitcoin_rows(session, token)
        else:
            url, params = URL.format(ticker=ticker), {"startDate": START, "format": "json"}
            rows = _get(session, token, url, params)
        if not rows:
            raise DataError(f"{ticker}: Tiingo returned no prices")
        frame = pd.DataFrame(rows)
        frame["date"] = pd.to_datetime(frame["date"], utc=True).dt.strftime("%Y-%m-%d")
        frame.set_index("date")[COLUMNS].to_csv(data_dir / f"{ticker}.csv")


def _get(session: requests.Session, token: str, url: str, params: dict) -> list[dict]:
    headers = {"Authorization": f"Token {token}"}
    response = session.get(url, params=params, headers=headers, timeout=60)
    if response.status_code in (401, 403):
        raise DataError("Tiingo refused the API token. Check it at tiingo.com.")
    response.raise_for_status()
    return response.json()


def _bitcoin_rows(session: requests.Session, token: str) -> list[dict]:
    """Bitcoin prices in the same form as the ETFs, without dividends or splits.

    Tiingo limits the days in one answer, so ask again from the last day until nothing is new.
    """
    params = {"tickers": BITCOIN.lower(), "resampleFreq": "1day", "startDate": START}
    days = {}
    while True:
        found = _get(session, token, CRYPTO_URL, params)
        page = {day["date"][:10]: day["close"] for day in found[0]["priceData"]} if found else {}
        if not page.keys() - days.keys():
            break
        days |= page
        params["startDate"] = max(days)
    return [
        {"date": day, "close": close, "adjClose": close, "divCash": 0.0, "splitFactor": 1.0}
        for day, close in sorted(days.items())
    ]


def load(tickers, data_dir: Path) -> dict[str, pd.DataFrame]:
    frames = {}
    for ticker in tickers:
        path = data_dir / f"{ticker}.csv"
        if not path.exists():
            raise DataError(f"{path} not found. Run 'algotrader download' first.")
        frames[ticker] = pd.read_csv(path, index_col="date", parse_dates=True)
    if BITCOIN in frames and "SPY" in frames:
        # Bitcoin trades every day and its day ends at midnight UTC, after the US market closes.
        # Keep only US trading days, so every rule shares one calendar.
        bitcoin = frames[BITCOIN]
        frames[BITCOIN] = bitcoin[bitcoin.index.isin(frames["SPY"].index)]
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
    frames = dict(frames)
    rates = frames.pop(TBILL, None)
    if rates is not None:
        if not rates["rate"].between(-1, 20).all() or not rates.index.is_monotonic_increasing:
            problems.append(f"{TBILL}: has rates out of range or dates out of order")
        gaps = rates.index.to_series().diff().dt.days
        if gaps.max() > 10:
            problems.append(f"{TBILL}: {gaps.max():.0f}-day gap before {gaps.idxmax().date()}")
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


def tbill_value(rates: pd.Series, days: pd.DatetimeIndex) -> pd.Series:
    """Value of money rolled in 3-month Treasury bills at each day's quoted discount rate."""
    price = 1 - rates.reindex(days, method="ffill") / 100 * 91 / 360
    held_days = days.to_series().diff().dt.days
    growth = (1 / price.shift(1)) ** (held_days / 91)
    return growth.fillna(1.0).cumprod()


def adjusted_closes(frames: dict[str, pd.DataFrame]) -> pd.DataFrame:
    closes = {t: frame["adjClose"] for t, frame in frames.items() if t != TBILL}
    prices = pd.DataFrame(closes)
    if BITCOIN in prices:
        # Early exchanges were sometimes closed, once for three days in January 2015 after a hack.
        prices[BITCOIN] = prices[BITCOIN].ffill(limit=3)
    if TBILL in frames:
        prices[TBILL] = tbill_value(frames[TBILL]["rate"], prices.index)
    return prices
