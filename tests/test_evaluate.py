from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from algotrader.cli import main
from algotrader.config import ASSETS, NEARBY_LOOKBACKS, PASS_MARKS
from algotrader.evaluate import evaluate, random_entry_sharpes, try_versions
from algotrader.strategy import RULES, trend_signal

FAST = replace(PASS_MARKS, random_runs=50)


@pytest.mark.parametrize(
    ("name", "start"),
    [
        ("trend", "2005-01-03"),
        ("strongest", "2005-02-01"),
        ("trend-wide", "2005-01-03"),
        ("dip", "2004-10-07"),
    ],
)
def test_every_check_runs_and_the_verdict_needs_all_of_them(prices, name, start):
    rule = RULES[name]
    result = evaluate(prices, rule, FAST)
    assert len(result.checks) == 7
    assert result.passed == all(c.passed for c in result.checks)
    # An average needs 12 month-ends; a 12-month return needs 13.
    assert result.start == pd.Timestamp(start)
    assert tuple(result.nearby.index) == rule.nearby
    # Higher costs always lower the return.
    returns = result.summary["annual_return"]
    assert returns[f"{rule.title}, 0.20% costs"] < returns[rule.title]


def test_earlier_trials_are_counted_once(prices):
    first = evaluate(prices, RULES["trend"], FAST)
    other = pd.DataFrame({"rule": ["other"], "setting": [3], "sharpe": [0.1]})
    again = evaluate(prices, RULES["trend"], FAST, earlier_trials=pd.concat([other, first.trials]))
    assert len(again.trials) == len(NEARBY_LOOKBACKS) + 1


def test_random_runs_match_the_rule_when_it_is_always_invested(prices):
    assets = list(ASSETS)
    weights = trend_signal(prices[assets], 12).dropna() * 0 + 1 / len(assets)
    cash = prices["BIL"].pct_change()
    for independent in (True, False):
        sharpes = random_entry_sharpes(prices, cash, weights, 0.0005, independent, runs=20, seed=1)
        assert len(sharpes) == (20 if independent else len(weights) - 1)
        assert np.allclose(sharpes, sharpes[0])


def test_backtest_command_writes_report_and_refuses_bad_data(prices, tmp_path):
    rule = RULES["strongest"]
    folder = tmp_path / "data"
    folder.mkdir()
    for ticker in rule.tickers:
        close = prices[ticker]
        frame = pd.DataFrame(
            {"close": close, "adjClose": close, "divCash": 0.0, "splitFactor": 1.0}
        )
        frame.to_csv(folder / f"{ticker}.csv", index_label="date")
    args = [
        "backtest",
        "--rule",
        rule.name,
        "--data",
        str(folder),
        "--results",
        str(tmp_path / "out"),
    ]
    assert main(args) == 0
    assert "# Strongest-ETFs rule:" in (tmp_path / "out" / "strongest.md").read_text()
    assert len(pd.read_csv(tmp_path / "out" / "trials.csv")) == len(NEARBY_LOOKBACKS)

    broken = pd.read_csv(folder / "EFA.csv").drop(index=50)
    broken.to_csv(folder / "EFA.csv", index=False)
    assert main(args) == 1


@pytest.mark.parametrize("name", RULES)
def test_every_rule_runs_and_batch_counting_matches(prices, name):
    result = evaluate(prices, RULES[name], FAST)
    counted = try_versions(prices, RULES[name])
    pd.testing.assert_frame_equal(result.trials, counted)
