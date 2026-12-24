"""Turn monthly holdings into daily account values, after costs.

Trades happen at the close of the rebalance day, one trading day after the prices behind the
decision. New holdings therefore earn nothing until the day after that.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def simulate_many(
    asset_returns: np.ndarray,
    cash_returns: np.ndarray,
    rebalance_rows: np.ndarray,
    weights: np.ndarray,
    cost: float | np.ndarray,
) -> np.ndarray:
    """Daily account returns for many sets of holdings at once.

    asset_returns: days x assets. weights: runs x rebalances x assets, each summing to at most 1.
    cost is a share of each trade's value, one number or one per asset.
    Whatever is not invested sits in cash. Returns runs x days. Day 0 is the first rebalance day.
    """
    runs, _, assets = weights.shape
    days = len(asset_returns)
    result = np.zeros((runs, days))
    held = np.zeros((runs, assets))  # share of the account in each ETF, drifting with prices
    ends = np.append(rebalance_rows[1:], days - 1)
    for step, (row, end) in enumerate(zip(rebalance_rows, ends)):
        target = weights[:, step, :]
        fee = (cost * np.abs(target - held)).sum(axis=1)
        result[:, row] = (1 + result[:, row]) * (1 - fee) - 1

        asset_growth = np.cumprod(1 + asset_returns[row + 1 : end + 1], axis=0)
        if not len(asset_growth):
            held = target
            continue
        cash_growth = np.cumprod(1 + cash_returns[row + 1 : end + 1])
        in_cash = 1 - target.sum(axis=1)
        value = target @ asset_growth.T + np.outer(in_cash, cash_growth)
        previous = np.hstack([np.ones((runs, 1)), value[:, :-1]])
        result[:, row + 1 : end + 1] = value / previous - 1
        held = target * asset_growth[-1] / value[:, -1:]
    return result


def simulate(
    prices: pd.DataFrame, cash: pd.Series, weights: pd.DataFrame, cost: float
) -> pd.Series:
    """Daily account returns for one table of target weights (rebalance days x assets)."""
    if (weights < 0).any().any() or (weights.sum(axis=1) > 1 + 1e-9).any():
        raise ValueError("Weights must be zero or more and add up to at most 1")
    first = weights.index[0]
    returns = prices[weights.columns].pct_change().loc[first:]
    if returns.isna().any().any():
        raise ValueError("Prices are missing during the test period")
    rows = returns.index.get_indexer(weights.index)
    if (rows < 0).any():
        raise ValueError("Every rebalance day must be a trading day")
    # Money in cash earns nothing before the cash ETF existed, which understates the result.
    cash_returns = cash.pct_change().reindex(returns.index).fillna(0.0)
    daily = simulate_many(
        returns.to_numpy(), cash_returns.to_numpy(), rows, weights.to_numpy()[None], cost
    )
    return pd.Series(daily[0], index=returns.index)
