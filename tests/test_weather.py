import numpy as np
import pandas as pd
import pytest

from algotrader import kalshi, weather


def world(edge, seed=3):
    """Contracts on ten cities. With `edge`, the market ignores part of the forecast."""
    rng = np.random.default_rng(seed)
    markets, quotes, forecasts, highs = [], [], [], []
    for series, station in weather.CITIES.items():
        for day in pd.date_range(weather.START, weather.END, freq="D", inclusive="left"):
            normal = 60.0
            centre = normal + rng.normal(0, 4)
            actual = round(centre + rng.normal(0, 2))
            highs.append((station, day, actual))
            for hours in weather.DECISIONS.values():
                run = day + pd.Timedelta(hours=hours - weather.RUN_AGE)
                forecasts.append((run, day, centre, 2.0, station))
            believed = normal if edge else centre
            for floor in (54, 57, 60, 63):
                name = f"{series}-{day:%y%b%d}-B{floor}".upper()
                open_, close = int(day.timestamp()) - 9 * 3600, int(day.timestamp()) + 29 * 3600
                markets.append(
                    (name, series, day, open_, close, floor, floor + 2, "between",
                     floor <= actual <= floor + 2, actual, 1000.0, True)
                )  # fmt: skip
                width = np.sqrt(20) if edge else 2.0
                top, bottom = (np.array((x - believed) / width) for x in (floor + 2.5, floor - 0.5))
                fair = float(kalshi.normal_cdf(top) - kalshi.normal_cdf(bottom))
                mid = round(fair, 2)  # nearly settled ones get no bid and are left out
                for hours in weather.DECISIONS.values():
                    for extra in (0, 1):
                        at = int(day.timestamp()) + (hours + extra) * 3600
                        quotes.append((name, at, mid - 0.01, mid + 0.01, mid - 0.03, mid + 0.03))
    names = "ticker series day open close floor cap type yes settled_high volume historical"
    return (
        pd.DataFrame(markets, columns=names.split()),
        pd.DataFrame(quotes, columns=["ticker", "time", "bid", "ask", "low", "high"]),
        pd.DataFrame(forecasts, columns=["run", "day", "txn", "xnd", "station"]),
        pd.DataFrame(highs, columns=["station", "day", "actual"]),
    )


@pytest.mark.parametrize("edge", [False, True])
def test_only_a_market_that_ignores_forecasts_passes(tmp_path, edge):
    markets, quotes, forecasts, highs = world(edge)
    markets.to_pickle(tmp_path / "markets.pkl")
    quotes.to_pickle(tmp_path / "quotes-a.pkl")
    forecasts.to_pickle(tmp_path / "forecast-a.pkl")
    highs.to_pickle(tmp_path / "actual-a.pkl")
    result = weather.run(tmp_path)
    assert result["station_check"] == 1
    assert result["pass"] is edge


@pytest.mark.parametrize("stamp", [0, 1])
def test_only_published_forecasts_are_used(stamp):
    day = pd.Timestamp("2026-07-04", tz="UTC")
    runs = pd.date_range(day - pd.Timedelta(days=1), day + pd.Timedelta(hours=18), freq="6h")
    runs += pd.Timedelta(hours=stamp)
    forecasts = pd.DataFrame({"run": runs, "day": day, "txn": 80.0, "xnd": 2.0, "station": "KNYC"})
    highs = pd.DataFrame({"station": ["KNYC"], "day": [day], "actual": [81]})
    lined = weather.line_up(forecasts, highs)
    assert len(lined) == len(weather.DECISIONS)
    assert (lined["decided"] - lined["run"] == pd.Timedelta(hours=3 - stamp)).all()


def test_ranges_cover_every_temperature_once():
    table = pd.DataFrame(
        {
            "type": ["less", "between", "between", "greater"],
            "floor": [None, 60, 62, 63],
            "cap": [60, 61, 63, None],
            "centre": 61.3,
            "spread": 2.0,
        }
    )
    assert weather.chance(table).sum() == pytest.approx(1)


def test_contract_day():
    assert weather.contract_day("KXHIGHNY-26DEC23-T65") == pd.Timestamp("2026-12-23", tz="UTC")
