import numpy as np
import pandas as pd
import pytest

from algotrader import kalshi


def world(days=120, informed=False, seed=1):
    """Bitcoin as a random walk, with fairly priced 15-minute contracts unless `informed`."""
    rng = np.random.default_rng(seed)
    start = int((kalshi.TEST_START - pd.Timedelta(days=days // 2)).timestamp())
    n = days * 1440
    step = 0.0004
    close = 60000 * np.exp(np.cumsum(rng.normal(0, step, n)))
    times = start + 60 * np.arange(1, n + 1)
    bitcoin = pd.DataFrame({"time": times, "close": close, "average": close})
    markets, quotes = [], []
    for i in range(1440 * 2 - 1, n - 16, 15):
        opened, closed = int(times[i]), int(times[i + 15])
        strike, final = close[i], close[i + 15]
        name = f"M{i}"
        markets.append((name, "KXBTC15M", opened, closed, strike, final >= strike, True))
        for m in range(1, 16):
            left = max((15 - m) * 60 - 40, 20)
            fair = float(
                kalshi.normal_cdf(
                    np.array(np.log(close[i + m] / strike) / (step / np.sqrt(60) * np.sqrt(left)))
                )
            )
            mid = np.clip(0.5 + (fair - 0.5) * (0.6 if informed else 1), 0.03, 0.97)
            bid, ask = round(mid - 0.01, 2), round(mid + 0.01, 2)
            quotes.append((name, opened + 60 * m, bid, ask, bid - 0.02, ask + 0.02))
    columns = ["ticker", "series", "open", "close", "strike", "yes", "historical"]
    return (
        pd.DataFrame(markets, columns=columns),
        pd.DataFrame(quotes, columns=["ticker", "time", "bid", "ask", "low", "high"]),
        bitcoin,
    )


def test_normal_cdf():
    values = kalshi.normal_cdf(np.array([-1.959964, 0.0, 1.0, 6.0]))
    assert values == pytest.approx([0.025, 0.5, 0.8413447, 1.0], abs=1e-6)


def test_fair_market_fails_and_mispriced_market_passes():
    for informed in (False, True):
        table, _ = kalshi.add_forecasts(kalshi.prepare(*world(informed=informed)))
        assert kalshi.judge(table)["pass"] is informed


def test_later_prices_do_not_change_earlier_rows():
    markets, quotes, bitcoin = world(days=10)
    cut = int(bitcoin["time"].iloc[8000])
    before = kalshi.prepare(markets, quotes, bitcoin)
    changed = bitcoin.copy()
    changed.loc[changed["time"] > cut, ["close", "average"]] *= 1.5
    after = kalshi.prepare(markets, quotes, changed)
    a, b = (t.loc[t["time"] <= cut, "z"].to_numpy() for t in (before, after))
    assert len(a) > 1000
    np.testing.assert_allclose(a, b)


def row(**changes):
    base = {
        "ticker": "A",
        "time": 0,
        "day": kalshi.TEST_START,
        "yes": True,
        "mix": 0.60,
        "bid": 0.50,
        "ask": 0.52,
        "next_low": 0.50,
        "next_high": 0.52,
    }
    return pd.DataFrame([{**base, **changes}])


def test_taker_pays_slippage_and_fee():
    trade = kalshi.simulate(row(), "taker").iloc[0]
    assert trade["price"] == pytest.approx(0.53)
    assert trade["profit"] == pytest.approx(1 - 0.53 - 0.07 * 0.53 * 0.47)


def test_maker_needs_a_trade_through_its_price():
    assert kalshi.simulate(row(), "maker").empty
    assert len(kalshi.simulate(row(), "maker-touch")) == 1
    trade = kalshi.simulate(row(next_low=0.49), "maker").iloc[0]
    assert (trade["side"], trade["price"]) == ("buy", 0.50)
    assert trade["profit"] == pytest.approx(0.50)


def test_maker_sell_loses_when_the_answer_is_yes():
    trade = kalshi.simulate(row(mix=0.40, next_high=0.55), "maker").iloc[0]
    assert (trade["side"], trade["price"]) == ("sell", 0.52)
    assert trade["profit"] == pytest.approx(-0.48)


def test_nearest_strikes_uses_the_opening_price():
    quarter = pd.DataFrame({"open": [0], "strike": [100.0]})
    hourly = pd.DataFrame({"open": 0, "close": 3600, "strike": [80.0, 90, 99, 101, 120]})
    assert kalshi.nearest_strikes(hourly, quarter)["strike"].tolist() == [90, 99, 101]


def test_candles_accept_both_field_names():
    old = [
        {
            "end_period_ts": 60,
            "yes_bid": {"close": "0.4"},
            "yes_ask": {"close": "0.5"},
            "price": None,
        }
    ]
    new = [
        {
            "end_period_ts": 60,
            "yes_bid": {"close_dollars": "0.4"},
            "yes_ask": {"close_dollars": "0.5"},
            "price": {"low_dollars": "0.3"},
        }
    ]
    assert kalshi.candle_rows("A", old)[0][2:4] == (0.4, 0.5)
    assert kalshi.candle_rows("A", new)[0][4] == 0.3


def test_bitcoin_download_keeps_clear_of_the_paper_bot():
    needs = {
        at: kalshi.bot_needs_tiingo(pd.Timestamp(at, tz="America/New_York"))
        for at in ("2026-12-28 10:00", "2026-12-28 12:20", "2026-12-28 13:00", "2026-12-26 10:00")
    }
    assert list(needs.values()) == [True, True, False, False]


def test_batches_stay_within_the_limit_and_lose_nothing():
    opened = np.repeat(np.arange(200) * 3600, 3)
    hourly = pd.DataFrame({"open": opened, "close": opened + 3600, "strike": range(600)})
    start = np.arange(800) * 900
    quarter = pd.DataFrame({"open": start, "close": start + 900, "strike": 1})
    markets = pd.concat([hourly, quarter])
    groups = kalshi.batches(markets)
    assert sum(map(len, groups)) == 1400
    assert max(len(g) for g in groups) > 15
    for g in groups:
        assert len(g) * ((g["close"].max() - g["open"].min()) / 60 + 1) <= 10_000
