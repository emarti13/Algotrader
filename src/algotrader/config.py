"""Settings and pass marks, fixed before any real result was seen.

Do not loosen a pass mark after a backtest has been run. If a rule fails, drop it.
"""

from dataclasses import dataclass

ASSETS = ("SPY", "EFA", "IEF", "VNQ", "GSG")
CASH = "BIL"  # 1-3 month Treasury bill ETF, used as the return on uninvested money
# Three-month Treasury bill rates from the Federal Reserve, for tests that start before BIL did.
TBILL = "TBILL"
BITCOIN = "BTCUSD"
SECTORS = ("XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY")

# Chosen for variety and for having prices since July 2006, not for past returns.
WIDE_ASSETS = (
    *("SPY", "IWM", "EFA", "EEM", "EWJ"),  # stocks: US large, US small, foreign, emerging, Japan
    "VNQ",  # US real estate
    *("IEF", "TLT", "LQD", "TIP"),  # bonds: 7-10 year and 20+ year Treasury, corporate, inflation
    *("GLD", "SLV", "USO", "GSG"),  # gold, silver, oil, broad commodities
    "FXE",  # euro
)

NEARBY_LOOKBACKS = (6, 7, 8, 9, 10, 11, 12)

BASE_COST = 0.0005  # 0.05% of the value of every ETF trade, buy or sell
STRESS_COST = 0.0020


@dataclass(frozen=True)
class PassMarks:
    max_drawdown: float = 0.20
    max_drawdown_vs_benchmark: float = 2 / 3
    max_nearby_sharpe_jump: float = 0.20  # between lookbacks one month apart
    min_deflated_sharpe: float = 0.95
    min_random_percentile: float = 0.95
    random_runs: int = 1000


PASS_MARKS = PassMarks()
