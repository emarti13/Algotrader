"""Decide which ETFs to hold.

Every rule returns a table of target shares of the account. Trades happen at the close of the day a
row is dated, so a row may use prices only up to the day before.

A month's closing price is known only once the month is over, so each decision is dated on the
first trading day of the next month and uses prices up to the day before.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import ClassVar

import numpy as np
import pandas as pd
from pandas.tseries.holiday import (
    AbstractHolidayCalendar,
    GoodFriday,
    USMemorialDay,
    USThanksgivingDay,
)
from pandas.tseries.offsets import CustomBusinessDay

from .config import (
    ASSETS,
    BASE_COST,
    BITCOIN,
    CASH,
    NEARBY_LOOKBACKS,
    PASS_MARKS,
    SECTORS,
    STRESS_COST,
    TBILL,
    WIDE_ASSETS,
)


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


def trend_weights(prices: pd.DataFrame, lookback: int, cash: pd.Series) -> pd.DataFrame:
    """An equal share for every ETF, kept in cash while its trend signal is off."""
    return trend_signal(prices, lookback) / prices.shape[1]


def strongest_weights(
    prices: pd.DataFrame, lookback: int, cash: pd.Series, hold: int = 3
) -> pd.DataFrame:
    """An equal share for each of the `hold` ETFs with the best return over `lookback` months.

    A share stays in cash when its ETF lost money over those months. Blank until every ETF has
    enough history.
    """
    closes = month_end_prices(prices)
    past_return = closes / closes.shift(lookback) - 1
    rank = past_return.rank(axis=1, ascending=False, method="first")
    chosen = (rank <= hold) & (past_return > 0)
    return (chosen / hold).where(past_return.notna().all(axis=1))


def dip_weights(prices: pd.DataFrame, threshold: int, cash: pd.Series) -> pd.DataFrame:
    """Buy after a sharp short drop in a rising market, and sell on the rebound (Connors).

    In when the 2-day RSI is below `threshold` and the close is above its 200-day average. Out when
    the close is above its 5-day average.
    """
    close = prices.iloc[:, 0]
    change = close.diff()
    gain = change.clip(lower=0).ewm(alpha=1 / 2, adjust=False).mean()
    loss = (-change.clip(upper=0)).ewm(alpha=1 / 2, adjust=False).mean()
    rsi = 100 * gain / (gain + loss)
    long_average = close.rolling(200).mean()
    enter = ((rsi < threshold) & (close > long_average)).to_numpy()
    leave = (close > close.rolling(5).mean()).to_numpy()
    held = np.zeros(len(close))
    for day in range(1, len(close)):
        held[day] = 0 if leave[day] else 1 if enter[day] else held[day - 1]
    decided = pd.DataFrame({prices.columns[0]: held}, index=prices.index)
    return decided.where(long_average.notna()).shift(1).iloc[1:]


class _MonthEndHolidays(AbstractHolidayCalendar):
    """The US market holidays that can fall within two trading days of a month's end."""

    rules: ClassVar = [GoodFriday, USMemorialDay, USThanksgivingDay]


def last_scheduled_days(index: pd.DatetimeIndex, count: int) -> pd.Series:
    """Whether each day is among its month's last `count` scheduled trading days.

    Uses the published holiday calendar, not later prices, so it is known in advance.
    """
    first, last = index[0].to_period("M").start_time, index[-1].to_period("M").end_time
    open_days = pd.date_range(
        first, last.normalize(), freq=CustomBusinessDay(calendar=_MonthEndHolidays())
    )
    late = open_days.to_series().groupby(open_days.to_period("M")).tail(count).index
    return pd.Series(index.isin(late), index=index)


def month_turn_weights(prices: pd.DataFrame, days: int, cash: pd.Series) -> pd.DataFrame:
    """Hold for the last trading day of each month and the first `days` of the next.

    Buying at the second-to-last close earns the last day's return. The calendar is known ahead, so
    no price is needed to decide.
    """
    index = prices.index
    day_of_month = pd.Series(1, index=index).groupby(index.to_period("M")).cumsum()
    held = last_scheduled_days(index, 2) | (day_of_month < days)
    # The first month in the data may be incomplete, so its day count can be wrong.
    held = held[index.to_period("M") > index[0].to_period("M")]
    return pd.DataFrame({prices.columns[0]: held.astype(float)})


def winter_weights(prices: pd.DataFrame, first_month: int, cash: pd.Series) -> pd.DataFrame:
    """Hold for the six months from `first_month` (11 = November to April), else cash."""
    days = rebalance_days(prices.index)
    held = (days.month - first_month) % 12 < 6
    return pd.DataFrame({prices.columns[0]: held.astype(float)}, index=days)


def calm_weights(
    prices: pd.DataFrame, window: int, cash: pd.Series, target: float = 0.15
) -> pd.DataFrame:
    """Hold less after volatile months: target variance over recent variance, never above 1."""
    variance = prices.pct_change().rolling(window).var() * 252
    known = variance.shift(1).loc[rebalance_days(prices.index)]
    return (target**2 / known).clip(upper=1)


def dual_momentum_weights(prices: pd.DataFrame, lookback: int, cash: pd.Series) -> pd.DataFrame:
    """US or foreign stocks, whichever rose more, while US stocks beat cash. Otherwise bonds.

    Columns must be US stocks, foreign stocks, bonds (Antonacci's Global Equities Momentum).
    """
    us, foreign, bonds = prices.columns
    closes = month_end_prices(prices)
    past = closes / closes.shift(lookback) - 1
    cash_closes = month_end_prices(cash.to_frame("cash"))["cash"]
    stocks = past[us] > cash_closes / cash_closes.shift(lookback) - 1
    abroad = past[foreign] > past[us]
    weights = pd.DataFrame({us: stocks & ~abroad, foreign: stocks & abroad, bonds: ~stocks})
    return weights.astype(float).where(past.notna().all(axis=1))


def balanced_weights(prices: pd.DataFrame, lookback: int, cash: pd.Series) -> pd.DataFrame:
    """Always invested, with each ETF's share in inverse proportion to its recent volatility."""
    volatility = prices.pct_change().rolling(21 * lookback).std()
    known = volatility.shift(1).loc[rebalance_days(prices.index)]
    inverse = (1 / known).where(known.notna().all(axis=1))
    return inverse.div(inverse.sum(axis=1), axis=0)


@dataclass(frozen=True)
class Rule:
    name: str
    title: str
    weights: Callable[[pd.DataFrame, int, pd.Series], pd.DataFrame]
    setting: int
    # True when each ETF is decided on its own, False when the ETFs compete for places.
    independent: bool
    assets: tuple[str, ...] = ASSETS
    cash: str = CASH
    nearby: tuple[int, ...] = NEARBY_LOOKBACKS
    setting_name: str = "Months looked back"
    base_cost: float = BASE_COST
    stress_cost: float = STRESS_COST
    max_drawdown: float = PASS_MARKS.max_drawdown

    @property
    def tickers(self) -> tuple[str, ...]:
        """Everything the test needs. SPY is always there for comparison."""
        return tuple(dict.fromkeys((*self.assets, "SPY", self.cash)))


SPY_ONLY = {"independent": True, "assets": ("SPY",), "cash": TBILL}

RULES = {
    rule.name: rule
    for rule in (
        Rule("trend", "Trend rule", trend_weights, 10, True),
        Rule("strongest", "Strongest-ETFs rule", strongest_weights, 12, False),
        Rule("trend-wide", "Trend rule, 15 markets", trend_weights, 10, True, WIDE_ASSETS),
        # Batch of seven, fixed together on 2026-12-24 before any of them was run.
        Rule(
            "dip",
            "Dip buying",
            dip_weights,
            10,
            nearby=(5, 10, 15, 20),
            setting_name="RSI level to buy below",
            **SPY_ONLY,
        ),
        Rule(
            "month-turn",
            "Turn of the month",
            month_turn_weights,
            3,
            nearby=(2, 3, 4, 5),
            setting_name="Days held in the new month",
            **SPY_ONLY,
        ),
        Rule(
            "winter",
            "Sell in May",
            winter_weights,
            11,
            nearby=(10, 11, 12),
            setting_name="First month held",
            **SPY_ONLY,
        ),
        Rule(
            "calm",
            "Volatility control",
            calm_weights,
            21,
            nearby=(10, 21, 42, 63),
            setting_name="Days of volatility measured",
            **SPY_ONLY,
        ),
        Rule(
            "dual-momentum",
            "Dual momentum",
            dual_momentum_weights,
            12,
            False,
            assets=("SPY", "EFA", "AGG"),
            cash=TBILL,
        ),
        Rule("sectors", "Sector momentum", strongest_weights, 12, False, SECTORS, TBILL),
        Rule("balanced", "Risk balancing", balanced_weights, 12, False, cash=TBILL),
        # Fixed before any Bitcoin price was loaded. Costs are Alpaca's highest crypto fee and four
        # times that. The 20% worst-fall limit does not apply, because the plan caps Bitcoin at 10%
        # of the account, but the rule must still fall no more than two-thirds as far as Bitcoin.
        Rule(
            "bitcoin",
            "Bitcoin trend rule",
            trend_weights,
            10,
            True,
            (BITCOIN,),
            TBILL,
            base_cost=0.0025,
            stress_cost=0.01,
            max_drawdown=1.0,
        ),
    )
}

BATCH = ("dip", "month-turn", "winter", "calm", "dual-momentum", "sectors", "balanced")
