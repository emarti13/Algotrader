"""Decide which ETFs to hold.

A month's closing price is known only once the month is over, so each decision is dated on the
first trading day of the next month and uses prices up to the day before.
"""

from __future__ import annotations

import pandas as pd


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
