import numpy as np
import pandas as pd
import pytest

from algotrader import earnings

HOUR = 3600


def world(edge, seed=5):
    """Companies with steady habits. With `edge`, the market prices every word at about 50 cents."""
    rng = np.random.default_rng(seed)
    words = [f"word{i}" for i in range(12)]
    calls, markets, quotes = [], [], []
    for c in range(50):
        habit = dict(zip(words, rng.beta(0.6, 0.6, len(words)), strict=True))
        for date in pd.date_range("2018-02-05", "2026-12-01", freq="91D", tz="UTC"):
            date += pd.Timedelta(days=c % 30)
            said = {w: int(rng.random() < p) for w, p in habit.items()}
            calls.append((f"C{c}", date, 6000, {w: n for w, n in said.items() if n}))
            if date < earnings.MODEL_END:
                continue
            call = int(date.timestamp()) + 20 * HOUR
            event = f"C{c}-{date:%y%b%d}"
            for w, p in habit.items():
                name = f"{event}-{w}"
                markets.append(
                    (name, "S", event, f"C{c}", w, call - 12 * 86400, call + HOUR, bool(said[w]),
                     9000.0, True, call)
                )  # fmt: skip
                mid = 0.5 if edge else float(np.clip(p, 0.03, 0.97))
                quotes += [
                    (name, call - h * HOUR, mid - 0.01, mid + 0.01, 100.0)
                    for h in range(200, 0, -8)
                ]
    names = "ticker series event company word open close yes volume historical call"
    return (
        pd.DataFrame(calls, columns=["company", "date", "length", "counts"]),
        pd.DataFrame(markets, columns=names.split()),
        pd.DataFrame(quotes, columns=["ticker", "time", "bid", "ask", "traded"]),
    )


@pytest.mark.parametrize("edge", [False, True])
def test_only_a_market_that_ignores_habits_passes(tmp_path, edge):
    calls, markets, quotes = world(edge)
    calls.to_pickle(tmp_path / "counts.pkl")
    markets.to_pickle(tmp_path / "markets.pkl")
    quotes.to_pickle(tmp_path / "quotes-a.pkl")
    result = earnings.run(tmp_path)
    assert result["labels"]["agree"] == 1
    assert result["pass"] is edge


def test_features_use_only_earlier_calls():
    calls, markets, _ = world(True)
    when = pd.Timestamp("2026-05-01", tz="UTC").timestamp()
    changed = calls.copy()
    late = changed["date"].map(lambda d: d.timestamp()) >= when - 2 * 86400
    changed.loc[late, "counts"] = [{"word1": 99}] * int(late.sum())
    flipped = markets.assign(yes=markets["yes"] ^ (markets["call"] >= when - 86400))
    before = earnings.History(calls, markets).features("C3", "word1", when)
    after = earnings.History(changed, flipped).features("C3", "word1", when)
    assert before == after


def test_counting_follows_the_contract_rules():
    label = "Dividend (2+ times)"
    forms = {w: earnings.parse_word(w) for w in ("SNAP / Food Stamp", "GLP-1", "Tariff", label)}
    assert forms[label][1] == 2
    turns = [
        ("Jo Chief", "We pay a dividend. " + "Costs rose. " * 200 + "Food stamps and GLP-1s."),
        ("Operator", "Our first question comes from the line of Al Analyst. Go ahead."),
        ("Al Analyst", "What about tariffs and the dividend?"),
        ("Jo Chief", "Tariffing is not something I discuss."),
    ]
    [(_, _, _, counts)] = earnings._count(([("X", None, turns)], forms))
    assert counts == {label: 1, "SNAP / Food Stamp": 1, "GLP-1": 1}


def test_fills_come_an_hour_after_the_decision():
    call = 1_780_000_000 // HOUR * HOUR
    market = pd.DataFrame(
        {"ticker": ["A"], "event": ["E"], "call": [call], "open": [call - 12 * 86400],
         "yes": [True]}
    )  # fmt: skip
    times = [call - 168 * HOUR, call - 167 * HOUR]
    quotes = pd.DataFrame(
        {"ticker": "A", "time": times, "bid": [0.40, 0.60], "ask": [0.42, 0.62], "traded": 5.0}
    )
    table = earnings.line_up(market, quotes).assign(chance=0.9)
    [filled] = earnings.trade(table, "chance", 0.05).to_dict("records")
    assert filled["price"] == 0.62
    assert filled["profit"] == pytest.approx(1 - 0.62 - 0.07 * 0.62 * 0.38)
