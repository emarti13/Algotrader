"""Run a rule against the pass marks."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import metrics
from .backtest import simulate, simulate_many
from .config import (
    PASS_MARKS,
    PassMarks,
)
from .strategy import Rule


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
    prices: pd.DataFrame,
    cash: pd.Series,
    weights: pd.DataFrame,
    cost: float,
    independent: bool,
    runs: int,
    seed: int,
) -> np.ndarray:
    """Sharpe ratios after sliding the pattern of holdings to another point in time.

    Each run keeps how often and how long every ETF is held, and loses only the timing. When the
    ETFs are decided independently, each one slides by its own random amount. Otherwise all slide
    together, so the account is never over-invested, and every possible slide is run once.
    """
    pattern = weights.to_numpy()
    months, assets = pattern.shape
    if independent:
        shifts = np.random.default_rng(seed).integers(0, months, size=(runs, 1, assets))
    else:
        shifts = np.arange(1, months)[:, None, None]
    rows = (np.arange(months)[None, :, None] + shifts) % months
    shifted = pattern[rows, np.arange(assets)[None, None, :]]

    returns = prices[weights.columns].pct_change().loc[weights.index[0] :]
    cash_returns = cash.reindex(returns.index).to_numpy()
    daily = simulate_many(
        returns.to_numpy(),
        cash_returns,
        returns.index.get_indexer(weights.index),
        shifted,
        cost,
    )
    return metrics.sharpe(daily - cash_returns)


def _versions(prices: pd.DataFrame, rule: Rule) -> dict[int, pd.DataFrame]:
    """Holdings for the rule and its nearby settings, all starting on the first shared day."""
    tables = {n: rule.weights(prices[list(rule.assets)], n, prices[rule.cash]) for n in rule.nearby}
    start = max(table.dropna().index[0] for table in tables.values())
    return {n: table.loc[start:] for n, table in tables.items()}


def _as_trials(rule: Rule, sharpes: pd.Series) -> pd.DataFrame:
    return pd.DataFrame({"rule": rule.name, "setting": sharpes.index, "sharpe": sharpes.values})


def merge_trials(earlier: pd.DataFrame | None, new: pd.DataFrame) -> pd.DataFrame:
    if earlier is None or not len(earlier):
        return new
    return pd.concat([earlier, new]).drop_duplicates(
        ["rule", "setting"], keep="last", ignore_index=True
    )


def try_versions(prices: pd.DataFrame, rule: Rule) -> pd.DataFrame:
    """Sharpe ratio of every version, so a batch can be judged against all of its versions."""
    sharpes = {}
    for setting, weights in _versions(prices, rule).items():
        returns = simulate(prices, prices[rule.cash], weights, rule.base_cost)
        cash = prices[rule.cash].pct_change().reindex(returns.index).fillna(0.0)
        sharpes[setting] = float(metrics.sharpe((returns - cash).to_numpy()))
    return _as_trials(rule, pd.Series(sharpes))


def evaluate(
    prices: pd.DataFrame,
    rule: Rule,
    marks: PassMarks = PASS_MARKS,
    seed: int = 1,
    earlier_trials: pd.DataFrame | None = None,
) -> Evaluation:
    assets = list(rule.assets)
    versions = _versions(prices, rule)
    weights = versions[rule.setting]

    hold_all = pd.DataFrame(1 / len(assets), index=weights.index, columns=assets)
    spy_only = pd.DataFrame({"SPY": 1.0}, index=weights.index)

    def run(weights: pd.DataFrame, cost: float) -> pd.Series:
        return simulate(prices, prices[rule.cash], weights, cost)

    main = run(weights, rule.base_cost)
    cash = prices[rule.cash].pct_change().reindex(main.index).fillna(0.0)
    nearby_returns = {n: run(w, rule.base_cost) for n, w in versions.items()}
    nearby = _sharpes(nearby_returns, cash)
    return judge(
        title=rule.title,
        benchmark_title="Benchmark (hold every ETF)",
        stress_label=f"{rule.stress_cost:.2%} costs",
        cash=cash,
        main=main,
        benchmark=run(hold_all, rule.base_cost),
        spy_only=run(spy_only, rule.base_cost),
        stressed=run(weights, rule.stress_cost),
        stressed_benchmark=run(hold_all, rule.stress_cost),
        nearby_returns=nearby_returns,
        jump=float(nearby.diff().abs().max()),
        random_sharpes=random_entry_sharpes(
            prices, cash, weights, rule.base_cost, rule.independent, marks.random_runs, seed
        ),
        trials=merge_trials(earlier_trials, _as_trials(rule, nearby)),
        max_drawdown=rule.max_drawdown,
        marks=marks,
    )


def _sharpes(versions: dict, cash: pd.Series) -> pd.Series:
    return pd.Series({n: float(metrics.sharpe((r - cash).to_numpy())) for n, r in versions.items()})


def judge(
    *,
    title: str,
    benchmark_title: str,
    stress_label: str,
    cash: pd.Series,
    main: pd.Series,
    benchmark: pd.Series,
    spy_only: pd.Series,
    stressed: pd.Series,
    stressed_benchmark: pd.Series,
    nearby_returns: dict,
    jump: float,
    random_sharpes: np.ndarray,
    trials: pd.DataFrame,
    max_drawdown: float,
    marks: PassMarks,
) -> Evaluation:
    """Hold daily returns, after costs, against all seven pass marks."""
    results = {
        title: main,
        benchmark_title: benchmark,
        "SPY only": spy_only,
        f"{title}, {stress_label}": stressed,
        f"Benchmark, {stress_label}": stressed_benchmark,
    }
    summary = pd.DataFrame({name: _summarise(r, cash) for name, r in results.items()}).T
    nearby = _sharpes(nearby_returns, cash)

    def beats(name: str, bench: str) -> bool:
        return summary.loc[name, "sharpe"] > summary.loc[bench, "sharpe"]

    def fall_ok(name: str, bench: str) -> bool:
        fall = summary.loc[name, "max_drawdown"]
        limit = marks.max_drawdown_vs_benchmark * summary.loc[bench, "max_drawdown"]
        return fall <= max_drawdown and fall <= limit

    def halves(returns: pd.Series) -> list[float]:
        middle = len(returns) // 2
        return [metrics.total_return(returns[:middle]), metrics.total_return(returns[middle:])]

    base, bench, _, base_stressed, bench_stressed = results
    base_halves = halves(main)
    stress_ok = (
        beats(base_stressed, bench_stressed)
        and fall_ok(base_stressed, bench_stressed)
        and min(halves(stressed)) > 0
    )
    nearby_totals = [metrics.total_return(r) for r in nearby_returns.values()]
    deflated = metrics.deflated_sharpe((main - cash).to_numpy(), trials["sharpe"].tolist())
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
            f"Costs at {stress_label.removesuffix(' costs')}",
            stress_ok,
            f"Sharpe {s.loc[base_stressed, 'sharpe']:.2f}, "
            f"benchmark {s.loc[bench_stressed, 'sharpe']:.2f}",
        ),
        Check(
            "Luck: deflated Sharpe",
            deflated > marks.min_deflated_sharpe,
            f"{deflated:.3f} after {len(trials)} versions tried",
        ),
        Check(
            "Luck: random entry",
            percentile >= marks.min_random_percentile,
            f"beats {percentile:.1%} of {len(random_sharpes)} random runs",
        ),
    ]
    return Evaluation(main.index[0], main.index[-1], summary, nearby, checks, trials)
