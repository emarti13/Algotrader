import numpy as np
import pandas as pd
import pytest

from algotrader import metrics


def test_max_drawdown_counts_a_fall_from_the_starting_value():
    assert metrics.max_drawdown(pd.Series([-0.1, 0.5, -0.2])) == pytest.approx(0.2)
    assert metrics.max_drawdown(pd.Series([-0.3, 0.1])) == pytest.approx(0.3)


def test_sharpe_of_constant_returns_is_zero():
    assert metrics.sharpe(np.zeros(10)) == 0


def test_deflated_sharpe_matches_the_published_example():
    # Bailey and Lopez de Prado (2014): yearly Sharpe 2.5 over 1250 days, 100 trials with
    # variance 1/2, skew -3, kurtosis 10 gives about 0.90.
    threshold = metrics.luck_threshold(np.sqrt(0.5 / 250), 100)
    result = metrics.probability_above(threshold, 2.5 / np.sqrt(250), 1250, -3, 10)
    assert result == pytest.approx(0.90, abs=0.005)


def test_more_trials_lower_the_deflated_sharpe():
    x = np.random.default_rng(0).normal(0.0005, 0.01, 2000)
    few = metrics.deflated_sharpe(x, [0.4, 0.6])
    many = metrics.deflated_sharpe(x, [0.4, 0.6] * 50)
    assert 0 < many < few < metrics.deflated_sharpe(x, [0.6]) < 1
