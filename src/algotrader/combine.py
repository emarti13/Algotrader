"""Run every rule at once, in equal parts of one account, against the same pass marks.

The account is brought back to its target every day and pays for each trade. Rules that hold the
same ETF share one position, so opposite trades cancel out.
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd

from . import metrics
from .backtest import simulate_many
from .config import BITCOIN, PASS_MARKS, TBILL, PassMarks
from .evaluate import Evaluation, judge, merge_trials
from .strategy import RULES, Rule

NAME = "combined"
TITLE = "All rules in equal parts"
RUNS_AT_ONCE = 50  # keeps the random runs within about 1 GB of memory


def rule_targets(prices: pd.DataFrame, rules: Iterable[Rule]) -> dict[str, pd.DataFrame]:
    """What each rule wants to hold on every day, from the first day all of them can run.

    Bitcoin prices start much later than the rest, so its rule is blank until it can run.
    """
    targets = {}
    for rule in rules:
        table = rule.weights(prices[list(rule.assets)], rule.setting, prices[TBILL])
        targets[rule.name] = table.dropna().reindex(prices.index).ffill()
    start = max(
        table.first_valid_index() for table in targets.values() if BITCOIN not in table.columns
    )
    return {name: table.loc[start:] for name, table in targets.items()}


def without_timing(targets: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """The benchmark: every rule holds all of its ETFs equally, from the day it can run."""
    return {
        name: (table.notna() / table.shape[1]).where(table.notna())
        for name, table in targets.items()
    }


def equal_parts(targets: dict[str, pd.DataFrame], assets: list[str]) -> np.ndarray:
    """Days x assets. Every rule that can run on a day gets the same share of the account."""
    running = sum(table.notna().any(axis=1).astype(int) for table in targets.values())
    total = sum(table.reindex(columns=assets).fillna(0.0) for table in targets.values())
    return total.div(running, axis=0).to_numpy()


def targets_for(prices: pd.DataFrame, day: pd.Timestamp) -> pd.Series:
    """Each ETF's share of the account at the close of `day`, decided from the days before it."""
    if day <= prices.index[-1]:
        raise ValueError(f"Prices must end before {day.date()}")
    # The rules need a row for the day they decide. None of them reads the prices in it.
    prices = pd.concat([prices, prices.iloc[[-1]].set_axis([day])])
    rules = list(RULES.values())
    assets = list(dict.fromkeys(asset for rule in rules for asset in rule.assets))
    return pd.Series(equal_parts(rule_targets(prices, rules), assets)[-1], index=assets)


def slide(targets: dict[str, pd.DataFrame], rng: np.random.Generator) -> dict[str, pd.DataFrame]:
    """Move each rule's holdings by its own random number of days, within the days it can run."""
    moved = {}
    for name, table in targets.items():
        values = table.to_numpy().copy()
        first = int(np.argmax(table.notna().any(axis=1)))
        values[first:] = np.roll(values[first:], rng.integers(len(table) - first), axis=0)
        moved[name] = pd.DataFrame(values, index=table.index, columns=table.columns)
    return moved


def evaluate_combined(
    prices: pd.DataFrame,
    marks: PassMarks = PASS_MARKS,
    seed: int = 1,
    earlier_trials: pd.DataFrame | None = None,
) -> Evaluation:
    rules = list(RULES.values())
    assets = list(dict.fromkeys(asset for rule in rules for asset in rule.assets))
    base_cost, stress_cost = (
        np.array([max(getattr(r, kind) for r in rules if a in r.assets) for a in assets])
        for kind in ("base_cost", "stress_cost")
    )
    targets = rule_targets(prices, rules)
    days = next(iter(targets.values())).index
    # Bitcoin is never held before it has prices, so its return there only needs to be a number.
    returns = prices[assets].pct_change().loc[days]
    returns[BITCOIN] = returns[BITCOIN].fillna(0.0)
    if returns.isna().any().any():
        raise ValueError("Prices are missing during the test period")
    cash = prices[TBILL].pct_change().loc[days]

    def run(holdings: list[np.ndarray], cost: np.ndarray) -> np.ndarray:
        rows = np.arange(len(days))
        return simulate_many(returns.to_numpy(), cash.to_numpy(), rows, np.stack(holdings), cost)

    def run_one(holdings: np.ndarray, cost: np.ndarray) -> pd.Series:
        return pd.Series(run([holdings], cost)[0], index=days)

    everything = equal_parts(targets, assets)
    benchmark = equal_parts(without_timing(targets), assets)
    spy_only = np.tile([float(asset == "SPY") for asset in assets], (len(days), 1))

    # The neighbours of this rule are the same mix with one rule left out.
    versions = {"none": run_one(everything, base_cost)}
    for name in targets:
        rest = {other: table for other, table in targets.items() if other != name}
        versions[name] = run_one(equal_parts(rest, assets), base_cost)
    nearby = pd.Series(
        {name: float(metrics.sharpe((r - cash).to_numpy())) for name, r in versions.items()}
    )
    # Numbered in the log: 0 is the full mix, 1 leaves out the first rule, and so on.
    tried = pd.DataFrame({"rule": NAME, "setting": range(len(nearby)), "sharpe": nearby.values})

    rng = np.random.default_rng(seed)
    random_sharpes = []
    for done in range(0, marks.random_runs, RUNS_AT_ONCE):
        count = min(RUNS_AT_ONCE, marks.random_runs - done)
        moved = [equal_parts(slide(targets, rng), assets) for _ in range(count)]
        random_sharpes.append(metrics.sharpe(run(moved, base_cost) - cash.to_numpy()))

    trials = merge_trials(earlier_trials, tried)
    result = judge(
        title=TITLE,
        benchmark_title="Benchmark (same ETFs and shares, no timing)",
        stress_label="0.20% (Bitcoin 1.00%) costs",
        cash=cash,
        main=versions["none"],
        benchmark=run_one(benchmark, base_cost),
        spy_only=run_one(spy_only, base_cost),
        stressed=run_one(everything, stress_cost),
        stressed_benchmark=run_one(benchmark, stress_cost),
        nearby_returns=versions,
        jump=float((nearby - nearby["none"]).abs().max()),
        random_sharpes=np.concatenate(random_sharpes),
        trials=trials,
        max_drawdown=marks.max_drawdown,
        marks=marks,
    )
    # Bitcoin's high ratios widen the spread between versions, which makes this check much harder.
    # The strict figure decides. The other is for information only.
    others = trials.loc[trials["rule"] != "bitcoin", "sharpe"].tolist()
    without = metrics.deflated_sharpe((versions["none"] - cash).to_numpy(), others)
    luck = next(check for check in result.checks if check.name == "Luck: deflated Sharpe")
    luck.detail += f"; {without:.3f} without the Bitcoin-only versions, for information"
    return result
