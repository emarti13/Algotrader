"""Run the rule against its pass marks."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import metrics
from .backtest import simulate, simulate_many
from .config import (
    ASSETS,
    BASE_COST,
    CASH,
    LOOKBACK_MONTHS,
    NEARBY_LOOKBACKS,
    PASS_MARKS,
    STRESS_COST,
    PassMarks,
)
from .strategy import trend_signal


@dataclass
class Check:
    name: str
    passed: bool
    detail: str


@dataclass
class Evaluation:
    start: pd.Timestamp
    end: pd.Timestamp
    summary: pd.DataFrame
    nearby: pd.Series
    checks: list[Check]
    trials: pd.DataFrame

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)


def _summarise(returns: pd.Series, cash: pd.Series) -> dict[str, float]:
    return {
        "annual_return": metrics.annual_return(returns),
        "volatility": metrics.annual_volatility(returns),
        "max_drawdown": metrics.max_drawdown(returns),
        "sharpe": float(metrics.sharpe((returns - cash).to_numpy())),
    }


def random_entry_sharpes(
    prices: pd.DataFrame, cash: pd.Series, signal: pd.DataFrame, cost: float, runs: int, seed: int
) -> np.ndarray:
    """Sharpe ratios after sliding each ETF's in/out pattern to a random point in time.

    Each run keeps how often and how long every ETF is held, and loses only the timing.
    """
    rng = np.random.default_rng(seed)
    pattern = signal.to_numpy()
    months, assets = pattern.shape
    shifts = rng.integers(0, months, size=(runs, 1, assets))
    rows = (np.arange(months)[None, :, None] + shifts) % months
    weights = pattern[rows, np.arange(assets)[None, None, :]] / assets

    returns = prices[signal.columns].pct_change().loc[signal.index[0] :]
    cash_returns = cash.reindex(returns.index).to_numpy()
    daily = simulate_many(
        returns.to_numpy(),
        cash_returns,
        returns.index.get_indexer(signal.index),
        weights,
        cost,
    )
    return metrics.sharpe(daily - cash_returns)


def evaluate(
    prices: pd.DataFrame,
    marks: PassMarks = PASS_MARKS,
    seed: int = 1,
    earlier_trials: pd.DataFrame | None = None,
) -> Evaluation:
    assets = list(ASSETS)
    signals = {n: trend_signal(prices[assets], n) for n in NEARBY_LOOKBACKS}
    # Every version starts on the same day, once the longest average has enough history.
    start = signals[max(NEARBY_LOOKBACKS)].dropna().index[0]
    signals = {n: s.loc[start:] for n, s in signals.items()}
    signal = signals[LOOKBACK_MONTHS]

    size = 1 / len(assets)
    hold_all = pd.DataFrame(size, index=signal.index, columns=assets)
    spy_only = hold_all[["SPY"]] * 0 + 1.0

    def run(weights: pd.DataFrame, cost: float) -> pd.Series:
        return simulate(prices, prices[CASH], weights, cost)

    trend = run(signal * size, BASE_COST)
    benchmark = run(hold_all, BASE_COST)
    cash = prices[CASH].pct_change().reindex(trend.index).fillna(0.0)
    results = {
        "Trend rule": trend,
        "Benchmark (hold all five)": benchmark,
        "SPY only": run(spy_only, BASE_COST),
        "Trend rule, 0.20% costs": run(signal * size, STRESS_COST),
        "Benchmark, 0.20% costs": run(hold_all, STRESS_COST),
    }
    summary = pd.DataFrame({name: _summarise(r, cash) for name, r in results.items()}).T

    nearby_returns = {n: run(s * size, BASE_COST) for n, s in signals.items()}
    nearby = pd.Series(
        {n: float(metrics.sharpe((r - cash).to_numpy())) for n, r in nearby_returns.items()}
    )
    trials = pd.DataFrame({"rule": "trend", "lookback": nearby.index, "sharpe": nearby.values})
    if earlier_trials is not None and len(earlier_trials):
        trials = pd.concat([earlier_trials, trials]).drop_duplicates(
            ["rule", "lookback"], keep="last", ignore_index=True
        )

    def beats(rule: str, bench: str) -> bool:
        return summary.loc[rule, "sharpe"] > summary.loc[bench, "sharpe"]

    def fall_ok(rule: str, bench: str) -> bool:
        fall = summary.loc[rule, "max_drawdown"]
        limit = marks.max_drawdown_vs_benchmark * summary.loc[bench, "max_drawdown"]
        return fall <= marks.max_drawdown and fall <= limit

    def halves(returns: pd.Series) -> list[float]:
        middle = len(returns) // 2
        return [metrics.total_return(returns[:middle]), metrics.total_return(returns[middle:])]

    base, bench, _, stressed, stressed_bench = results
    base_halves = halves(trend)
    stress_ok = (
        beats(stressed, stressed_bench)
        and fall_ok(stressed, stressed_bench)
        and min(halves(results[stressed])) > 0
    )
    nearby_totals = [metrics.total_return(r) for r in nearby_returns.values()]
    jump = float(nearby.diff().abs().max())
    deflated = metrics.deflated_sharpe((trend - cash).to_numpy(), trials["sharpe"].tolist())
    random_sharpes = random_entry_sharpes(prices, cash, signal, BASE_COST, marks.random_runs, seed)
    percentile = float((summary.loc[base, "sharpe"] > random_sharpes).mean())

    s = summary
    checks = [
        Check(
            "Return for risk",
            beats(base, bench),
            f"Sharpe {s.loc[base, 'sharpe']:.2f}, benchmark {s.loc[bench, 'sharpe']:.2f}",
        ),
        Check(
            "Worst fall from a peak",
            fall_ok(base, bench),
            f"{s.loc[base, 'max_drawdown']:.1%}, benchmark {s.loc[bench, 'max_drawdown']:.1%}",
        ),
        Check(
            "Both halves make money",
            min(base_halves) > 0,
            f"{base_halves[0]:+.1%} then {base_halves[1]:+.1%}",
        ),
        Check(
            "Nearby settings",
            min(nearby_totals) > 0 and jump <= marks.max_nearby_sharpe_jump,
            f"Sharpe {nearby.min():.2f} to {nearby.max():.2f}, largest jump {jump:.2f}",
        ),
        Check(
            "Costs at 0.20%",
            stress_ok,
            f"Sharpe {s.loc[stressed, 'sharpe']:.2f}, "
            f"benchmark {s.loc[stressed_bench, 'sharpe']:.2f}",
        ),
        Check(
            "Luck: deflated Sharpe",
            deflated > marks.min_deflated_sharpe,
            f"{deflated:.3f} after {len(trials)} versions tried",
        ),
        Check(
            "Luck: random entry",
            percentile >= marks.min_random_percentile,
            f"beats {percentile:.1%} of {marks.random_runs} random runs",
        ),
    ]
    return Evaluation(trend.index[0], trend.index[-1], summary, nearby, checks, trials)
