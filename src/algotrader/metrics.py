"""Performance measures."""

from __future__ import annotations

import math
from statistics import NormalDist

import numpy as np
import pandas as pd

TRADING_DAYS = 252
NORMAL = NormalDist()
EULER_GAMMA = 0.5772156649015329


def sharpe(excess: np.ndarray, axis: int = -1) -> np.ndarray:
    """Yearly Sharpe ratio of daily returns in excess of cash."""
    excess = np.asarray(excess)
    spread = excess.std(axis=axis, ddof=1)
    ratio = np.divide(
        excess.mean(axis=axis), spread, out=np.zeros_like(spread), where=spread > 1e-12
    )
    return ratio * math.sqrt(TRADING_DAYS)


def total_return(returns: pd.Series) -> float:
    return float((1 + returns).prod() - 1)


def annual_return(returns: pd.Series) -> float:
    return (1 + total_return(returns)) ** (TRADING_DAYS / len(returns)) - 1


def annual_volatility(returns: pd.Series) -> float:
    return float(returns.std(ddof=1) * math.sqrt(TRADING_DAYS))


def max_drawdown(returns: pd.Series) -> float:
    """Largest fall from a peak, as a positive number."""
    value = np.concatenate([[1.0], (1 + returns.to_numpy()).cumprod()])
    return float((1 - value / np.maximum.accumulate(value)).max())


def luck_threshold(spread: float, trials: int) -> float:
    """Best Sharpe ratio expected from `trials` worthless versions whose ratios vary by `spread`."""
    if trials < 2:
        return 0.0
    return spread * (
        (1 - EULER_GAMMA) * NORMAL.inv_cdf(1 - 1 / trials)
        + EULER_GAMMA * NORMAL.inv_cdf(1 - 1 / (trials * math.e))
    )


def probability_above(
    threshold: float, ratio: float, days: int, skew: float, kurtosis: float
) -> float:
    """Probability that the true daily Sharpe ratio is above `threshold`, given the measured one."""
    error = math.sqrt(1 - skew * ratio + (kurtosis - 1) / 4 * ratio**2)
    return NORMAL.cdf((ratio - threshold) * math.sqrt(days - 1) / error)


def deflated_sharpe(excess: np.ndarray, trial_sharpes: list[float]) -> float:
    """Probability that the true Sharpe ratio beats the best expected from luck alone.

    Bailey and Lopez de Prado (2014). `trial_sharpes` holds the yearly Sharpe ratio of every
    version tried, including this one.
    """
    x = np.asarray(excess, dtype=float)
    z = (x - x.mean()) / x.std()
    trials = len(trial_sharpes)
    spread = np.std(trial_sharpes, ddof=1) / math.sqrt(TRADING_DAYS) if trials > 1 else 0.0
    return probability_above(
        luck_threshold(spread, trials),
        x.mean() / x.std(ddof=1),
        len(x),
        (z**3).mean(),
        (z**4).mean(),
    )
