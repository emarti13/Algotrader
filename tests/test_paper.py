from datetime import datetime
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from algotrader import paper
from algotrader.combine import equal_parts, rule_targets, targets_for
from algotrader.config import BITCOIN
from algotrader.paper import NEW_YORK, Alpaca, Order, PaperError, plan_orders, run_day
from algotrader.strategy import RULES

DAY = "2013-01-02"
BEFORE_CLOSE = datetime(2013, 1, 2, 15, 40, tzinfo=NEW_YORK)


class PretendBroker:
    """Keeps orders and refuses a repeated id, as Alpaca does."""

    def __init__(self, held=None, close="16:00", days=("2012-12-31", DAY), refuse=()):
        self.held, self.close, self.days, self.refuse = held or {}, close, days, set(refuse)
        self.orders = {}
        self.blocked = False
        self.unfilled = set()

    def account(self):
        return {
            "status": "ACTIVE",
            "trading_blocked": self.blocked,
            "account_blocked": False,
            "equity": "100000",
        }

    def positions(self):
        return self.held

    def trading_days(self, start, end):
        return [{"date": day, "close": self.close} for day in self.days]

    def orders_since(self, start):
        return [
            {
                "client_order_id": name,
                "status": "expired" if order.ticker in self.unfilled else "filled",
            }
            for name, order in self.orders.items()
        ]

    def submit(self, order, day):
        name = order.client_id(day)
        assert name not in self.orders
        if order.ticker in self.refuse:
            raise PaperError("Alpaca answered 403: insufficient buying power")
        self.orders[name] = order


@pytest.fixture
def run(prices, tmp_path):
    def go(broker, now=BEFORE_CLOSE, **options):
        return run_day(broker, tmp_path, lambda expected: prices, now, **options)

    return go


def test_live_targets_match_the_backtest(prices):
    rules = list(RULES.values())
    table = rule_targets(prices, rules)
    assets = list(dict.fromkeys(asset for rule in rules for asset in rule.assets))
    expected = pd.DataFrame(
        equal_parts(table, assets), index=next(iter(table.values())).index, columns=assets
    )
    # Every day over two month-ends, using only the prices before it.
    for day in prices.loc["2012-10-25":"2012-12-05"].index:
        live = targets_for(prices.loc[: day - pd.Timedelta(days=1)], day)
        pd.testing.assert_series_equal(live, expected.loc[day], check_names=False)
    with pytest.raises(ValueError, match="must end before"):
        targets_for(prices, prices.index[-1])


def test_orders_reach_the_targets_without_overspending():
    weights = pd.Series({"SPY": 0.5, "IEF": 0.3, "GLD": 0.0, BITCOIN: 0.1})
    last = pd.Series({"SPY": 600.0, "IEF": 95.0, "GLD": 400.0, BITCOIN: 90000.0})
    held = {"GLD": 7.0, "IEF": 400.0}
    orders = plan_orders(weights, last, 100_000, held)
    assert orders[0].side == "sell" and orders[-1].side == "buy"
    assert {(o.ticker, o.side, o.quantity) for o in orders} == {
        ("SPY", "buy", 83),
        ("IEF", "sell", 85),
        ("GLD", "sell", 7),
        (BITCOIN, "buy", 0.1111),
    }


def test_small_changes_are_left_alone():
    weights = pd.Series({BITCOIN: 0.1})
    last = pd.Series({BITCOIN: 90000.0})
    assert plan_orders(weights, last, 100_000, {BITCOIN: 0.1109}) == []


@pytest.mark.parametrize(
    ("weights", "held", "message"),
    [
        ({"SPY": 1.2}, {}, "at most the whole account"),
        ({"SPY": -0.1}, {}, "zero or more"),
        ({"SPY": 0.5}, {"TSLA": 1.0}, "did not buy"),
        ({"SPY": 0.5}, {"SPY": -3.0}, "short"),
    ],
)
def test_unsafe_situations_stop_before_any_order(weights, held, message):
    with pytest.raises(PaperError, match=message):
        plan_orders(pd.Series(weights), pd.Series({"SPY": 600.0}), 100_000, held)


def test_a_day_is_traded_once(run):
    broker = PretendBroker()
    first = run(broker)
    assert first["status"] == "done" and len(first["orders"]) == len(broker.orders) > 5
    assert run(broker)["status"] == "already done"


def test_a_retry_sends_only_what_is_missing(run):
    broker = PretendBroker(refuse=["SPY"])
    with pytest.raises(PaperError, match="buy .* SPY: .*insufficient"):
        run(broker)
    accepted = dict(broker.orders)
    broker.refuse = set()
    assert run(broker)["status"] == "done"
    assert set(broker.orders) - set(accepted) == {f"algotrader-{DAY}-SPY"}


def test_nothing_is_sent_when_it_should_not_be(run, tmp_path):
    broker = PretendBroker()
    assert run(broker, dry_run=True)["orders"]
    assert run(PretendBroker(days=("2012-12-31",)))["status"] == "market closed today"
    # In the morning everything is checked, but only the run before the close trades.
    morning = BEFORE_CLOSE.replace(hour=10)
    assert run(broker, now=morning)["status"] == "ready, waiting for the close"
    late = BEFORE_CLOSE.replace(minute=58)
    assert run(broker, now=late)["status"] == "too late to trade today"
    broker.close = "13:00"
    assert run(broker)["status"] == "too late to trade today"
    broker.close, broker.blocked = "16:00", True
    with pytest.raises(PaperError, match="blocked"):
        run(broker)
    broker.blocked = False
    (tmp_path / "OFF").touch()
    assert run(broker)["status"] == "switched off"
    assert not broker.orders


def test_late_or_unreviewed_prices_stop_trading(prices, tmp_path, monkeypatch):
    prices = prices.copy()
    frames = {
        ticker: pd.DataFrame({"close": p, "adjClose": p, "divCash": 0.0, "splitFactor": 1.0})
        for ticker, p in prices.items()
        if ticker != "TBILL"
    }
    frames["TBILL"] = pd.DataFrame({"rate": 4.0}, index=prices.index)
    monkeypatch.setattr(paper.data, "download", lambda *a, **k: None)
    monkeypatch.setattr(paper.data, "load", lambda *a, **k: frames)
    last = str(prices.index[-1].date())
    assert len(paper.latest_prices(tmp_path, "x", last)) == len(prices)
    with pytest.raises(PaperError, match="expected 2013-01-02"):
        paper.latest_prices(tmp_path, "x", DAY)
    frames["SPY"].iloc[-1, :2] *= 1.4
    with pytest.raises(PaperError, match="New data problems.*SPY: moved"):
        paper.latest_prices(tmp_path, "x", last)


def test_alpaca_requests():
    calls = []

    def request(method, url, headers, timeout, **arguments):
        calls.append((method, url, arguments))
        return SimpleNamespace(
            status_code=200, ok=True, json=lambda: [{"symbol": "BTCUSD", "qty": "0.5"}]
        )

    broker = Alpaca("key", "secret", SimpleNamespace(request=request))
    broker.submit(Order("SPY", "buy", 83.0), DAY)
    broker.submit(Order(BITCOIN, "sell", 0.1111), DAY)
    assert broker.positions() == {BITCOIN: 0.5}
    assert all(url.startswith("https://paper-api.alpaca.markets/v2/") for _, url, _ in calls)
    spy, bitcoin = calls[0][2]["json"], calls[1][2]["json"]
    assert (spy["qty"], spy["time_in_force"], spy["symbol"]) == ("83", "day", "SPY")
    assert (bitcoin["qty"], bitcoin["time_in_force"], bitcoin["symbol"]) == (
        "0.1111",
        "gtc",
        "BTC/USD",
    )
    assert spy["client_order_id"] == f"algotrader-{DAY}-SPY"
    assert np.all([call[0] == "POST" for call in calls[:2]])


def test_refused_keys_are_explained():
    reply = SimpleNamespace(status_code=401, ok=False, text="")
    broker = Alpaca("key", "secret", SimpleNamespace(request=lambda *a, **k: reply))
    with pytest.raises(PaperError, match="paper keys"):
        broker.account()


def test_a_retry_downloads_only_late_prices(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(paper.data, "download", lambda tickers, *a, **k: asked.extend(tickers))
    monkeypatch.setattr(paper.data, "load", lambda *a, **k: {})
    monkeypatch.setattr(paper.data, "find_problems", lambda frames: ["stop here"])
    (tmp_path / "SPY.csv").write_text("date,close\n2012-12-28,1\n2012-12-31,1\n")
    (tmp_path / "EFA.csv").write_text("date,close\n2012-12-27,1\n2012-12-28,1\n")
    with pytest.raises(PaperError, match="stop here"):
        paper.latest_prices(tmp_path, "x", "2012-12-31")
    assert "SPY" not in asked and {"EFA", "IEF", "TBILL"} <= set(asked)


def test_a_short_day_trades_before_its_early_close(run):
    broker = PretendBroker(close="13:00")
    assert run(broker, now=BEFORE_CLOSE.replace(hour=12))["status"] == "done"
    assert broker.orders


def test_unfilled_orders_are_reported(run, monkeypatch):
    monkeypatch.setattr(paper, "SECONDS_BETWEEN_CHECKS", 0)
    broker = PretendBroker()
    broker.unfilled = {"SPY"}
    assert run(broker)["not_filled"] == [f"algotrader-{DAY}-SPY"]
