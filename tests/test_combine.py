from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from algotrader.combine import (
    equal_parts,
    evaluate_combined,
    rule_targets,
    slide,
    without_timing,
)
from algotrader.config import BITCOIN, PASS_MARKS
from algotrader.strategy import RULES

DAYS = pd.bdate_range("2020-01-01", periods=4)


def table(values, *columns):
    return pd.DataFrame(values, index=DAYS, columns=list(columns), dtype=float)


@pytest.fixture
def late_bitcoin(prices):
    """As in the real data, Bitcoin prices start years after the others."""
    prices.loc[:"2008-06-30", BITCOIN] = np.nan
    return prices


def test_each_running_rule_gets_the_same_share():
    targets = {
        "a": table([[1, 0], [0.5, 0.5], [0, 0], [0, 1]], "SPY", "IEF"),
        "late": table([[np.nan], [np.nan], [1], [0]], BITCOIN),
    }
    mix = equal_parts(targets, ["SPY", "IEF", BITCOIN])
    assert mix.tolist() == [[1, 0, 0], [0.5, 0.5, 0], [0, 0, 0.5], [0, 0.5, 0]]
    held = equal_parts(without_timing(targets), ["SPY", "IEF", BITCOIN])
    assert held.tolist() == [[0.5, 0.5, 0], [0.5, 0.5, 0], [0.25, 0.25, 0.5], [0.25, 0.25, 0.5]]


def test_sliding_keeps_the_holdings_and_the_blank_start():
    late = {"late": table([[np.nan], [np.nan], [1], [0]], BITCOIN)}
    for seed in range(5):
        moved = slide(late, np.random.default_rng(seed))["late"][BITCOIN]
        assert moved.isna().tolist() == [True, True, False, False]
        assert sorted(moved.dropna()) == [0, 1]


@pytest.mark.parametrize("removed", [1, 7, 30, 100])
def test_no_decision_uses_later_prices(late_bitcoin, removed):
    rules = list(RULES.values())
    full = rule_targets(late_bitcoin, rules)
    earlier = rule_targets(late_bitcoin.iloc[:-removed], rules)
    for name, targets in earlier.items():
        pd.testing.assert_frame_equal(targets, full[name].iloc[:-removed], check_freq=False)


def test_all_checks_run_on_the_combined_account(late_bitcoin):
    result = evaluate_combined(late_bitcoin, replace(PASS_MARKS, random_runs=5))
    assert len(result.checks) == 7
    assert list(result.nearby.index) == ["none", *RULES]
    assert len(result.trials) == len(RULES) + 1
    returns = result.summary["annual_return"]
    assert returns.iloc[3] < returns.iloc[0]
    assert returns.iloc[4] < returns.iloc[1]
