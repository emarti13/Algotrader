from types import SimpleNamespace

import pandas as pd
import pytest

from algotrader import data


def make_frame(closes, divs=None, start="2020-01-01"):
    days = pd.bdate_range(start, periods=len(closes), name="date")
    frame = pd.DataFrame({"close": closes, "divCash": divs or 0.0, "splitFactor": 1.0}, index=days)
    ratio = (frame["close"] + frame["divCash"]) / frame["close"].shift()
    frame["adjClose"] = ratio.fillna(100.0).cumprod()
    return frame.astype(float)


def test_clean_data_has_no_problems():
    frame = make_frame([100, 101, 100, 102], [0, 0, 1, 0])
    assert data.find_problems({"SPY": frame, "EFA": frame.copy()}) == []


def test_each_kind_of_problem_is_reported():
    good = make_frame([100, 101, 100, 102, 103])
    missing = good.drop(good.index[2])
    ignored_dividend = make_frame([100, 101, 100, 102, 103], [0, 0, 5, 0, 0])
    ignored_dividend["adjClose"] = ignored_dividend["close"]
    frames = {
        "SPY": good,
        "GAP": missing,
        "DIV": ignored_dividend,
        "JUMP": make_frame([100, 101, 160, 161, 162]),
        "SHORT": good.iloc[:-1],
        "ZERO": good.assign(close=0.0),
    }
    text = "\n".join(data.find_problems(frames))
    assert "GAP: 1 missing days, first 2020-01-03" in text
    assert "DIV: dividend or split adjustment looks wrong on 2020-01-03" in text
    assert "JUMP: moved" in text
    assert "SHORT: ends 2020-01-06" in text
    assert "ZERO: has zero" in text
    assert "SPY" not in text


class FakeSession:
    def __init__(self, rows, status_code=200):
        self.rows, self.headers, self.status_code = rows, None, status_code

    def get(self, url, params, headers, timeout):
        self.headers = headers
        return self

    def raise_for_status(self):
        pass

    def json(self):
        return self.rows


def test_download_and_load(tmp_path):
    row = {"close": 1.5, "adjClose": 1.4, "divCash": 0, "splitFactor": 1, "volume": 9}
    session = FakeSession([{"date": "2020-01-02T00:00:00.000Z", **row}])
    data.download(["SPY"], tmp_path, token="secret", session=session)
    assert session.headers["Authorization"] == "Token secret"
    frame = data.load(["SPY"], tmp_path)["SPY"]
    assert frame.index[0] == pd.Timestamp("2020-01-02")
    assert frame["adjClose"].iloc[0] == 1.4
    assert "secret" not in (tmp_path / "SPY.csv").read_text()


def test_missing_token_and_files_are_explained(tmp_path, monkeypatch):
    monkeypatch.delenv("TIINGO_API_KEY", raising=False)
    with pytest.raises(data.DataError, match="TIINGO_API_KEY"):
        data.download(["SPY"], tmp_path)
    with pytest.raises(data.DataError, match="not found"):
        data.load(["SPY"], tmp_path)


def test_refused_token_is_explained(tmp_path):
    with pytest.raises(data.DataError, match="refused the API token"):
        data.download(["SPY"], tmp_path, token="bad", session=FakeSession([], 403))


def test_tbill_value_grows_at_the_quoted_rate():
    days = pd.bdate_range("2020-01-01", "2021-01-01")
    rates = pd.Series([4.0], index=[pd.Timestamp("2019-12-31")])
    value = data.tbill_value(rates, days)
    # A 4% discount rate on 91-day bills compounds to about 4.16% over a 366-day year.
    assert value.iloc[-1] / value.iloc[0] - 1 == pytest.approx(0.0418, abs=0.0005)


def test_tbill_rate_problems_are_reported():
    good = make_frame([100, 101, 102])
    rates = pd.DataFrame({"rate": [4.0, 99.0]}, index=pd.to_datetime(["2020-01-01", "2020-03-01"]))
    text = "\n".join(data.find_problems({"SPY": good, "TBILL": rates}))
    assert "TBILL: has rates out of range" in text
    assert "60-day gap" in text


def test_bitcoin_keeps_only_us_trading_days(tmp_path):
    make_frame([100, 101, 102]).rename_axis("date").to_csv(tmp_path / "SPY.csv")
    every_day = pd.date_range("2020-01-01", periods=10)
    bitcoin = pd.DataFrame(
        {"close": 7000.0, "adjClose": 7000.0, "divCash": 0.0, "splitFactor": 1.0},
        index=every_day.rename("date"),
    )
    bitcoin.to_csv(tmp_path / "BTCUSD.csv")
    frames = data.load(["SPY", "BTCUSD"], tmp_path)
    assert frames["BTCUSD"].index.isin(frames["SPY"].index).all()
    assert len(frames["BTCUSD"]) == 3


def test_bitcoin_download_asks_until_nothing_is_new(tmp_path):
    every_day = [f"2020-01-0{n}T00:00:00+00:00" for n in range(1, 8)]

    class Session:
        def get(self, url, params, headers, timeout):
            later = [day for day in every_day if day[:10] >= params["startDate"]]
            answer = [{"priceData": [{"date": day, "close": 7000.0} for day in later[:3]]}]
            return SimpleNamespace(
                status_code=200, raise_for_status=lambda: None, json=lambda: answer
            )

    data.download(["BTCUSD"], tmp_path, token="x", session=Session())
    saved = pd.read_csv(tmp_path / "BTCUSD.csv")
    assert saved["date"].tolist() == [day[:10] for day in every_day]
