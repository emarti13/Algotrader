import numpy as np
import pandas as pd
import pytest

from algotrader.config import ASSETS, BITCOIN, CASH, SECTORS, TBILL, WIDE_ASSETS

TICKERS = list(dict.fromkeys([*ASSETS, CASH, *WIDE_ASSETS, "AGG", *SECTORS, BITCOIN]))


@pytest.fixture
def prices():
    """Made-up prices. They exercise the code and say nothing about the strategy."""
    rng = np.random.default_rng(7)
    days = pd.bdate_range("2004-01-01", "2012-12-31")
    moves = rng.normal(0.0003, 0.01, size=(len(days), len(TICKERS)))
    frame = pd.DataFrame(100 * np.cumprod(1 + moves, axis=0), index=days, columns=TICKERS)
    frame["BIL"] = 100 * (1 + 0.02 / 252) ** np.arange(len(days))
    frame[TBILL] = frame["BIL"]
    return frame
