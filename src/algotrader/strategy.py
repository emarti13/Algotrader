"""Decide which ETFs to hold.

A month's closing price is known only once the month is over, so each decision is dated on the
first trading day of the next month and uses prices up to the day before.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import pandas as pd

from .config import ASSETS, CASH, WIDE_ASSETS


def rebalance_days(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """First trading day of every month after the first month in the data."""
    months = index.to_period("M")
    return index[1:][months[1:] != months[:-1]]


def month_end_prices(prices: pd.DataFrame) -> pd.DataFrame:
    """Each completed month's last close, dated on the following rebalance day."""
    return prices.shift(1).loc[rebalance_days(prices.index)]


def trend_signal(prices: pd.DataFrame, lookback: int) -> pd.DataFrame:
    """1 where the month-end close is above its average over `lookback` month-ends, else 0.

    Blank until an ETF has enough history.
    """
    closes = month_end_prices(prices)
    average = closes.rolling(lookback, min_periods=lookback).mean()
    return (closes > average).astype(float).where(average.notna())


def trend_weights(prices: pd.DataFrame, lookback: int) -> pd.DataFrame:
    """An equal share for every ETF, kept in cash while its trend signal is off."""
    return trend_signal(prices, lookback) / prices.shape[1]


def strongest_weights(prices: pd.DataFrame, lookback: int, hold: int = 3) -> pd.DataFrame:
    """An equal share for each of the `hold` ETFs with the best return over `lookback` months.

    A share stays in cash when its ETF lost money over those months. Blank until every ETF has
    enough history.
    """
    closes = month_end_prices(prices)
    past_return = closes / closes.shift(lookback) - 1
    rank = past_return.rank(axis=1, ascending=False, method="first")
    chosen = (rank <= hold) & (past_return > 0)
    return (chosen / hold).where(past_return.notna().all(axis=1))


@dataclass(frozen=True)
class Rule:
    name: str
    title: str
    weights: Callable[[pd.DataFrame, int], pd.DataFrame]
    lookback: int
    # True when each ETF is decided on its own, False when the ETFs compete for places.
    independent: bool
    assets: tuple[str, ...] = ASSETS

    @property
    def tickers(self) -> tuple[str, ...]:
        return (*self.assets, CASH)


RULES = {
    rule.name: rule
    for rule in (
        Rule("trend", "Trend rule", trend_weights, lookback=10, independent=True),
        Rule("strongest", "Strongest-ETFs rule", strongest_weights, lookback=12, independent=False),
        Rule(
            "trend-wide",
            "Trend rule, 15 markets",
            trend_weights,
            lookback=10,
            independent=True,
            assets=WIDE_ASSETS,
        ),
    )
}
