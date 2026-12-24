"""Do free public forecasts beat the prices of Kalshi's daily high-temperature contracts?

Same method and pass marks as `kalshi.py`: public prices only, no orders, settings fitted on the
early period and judged on the later one. Everything below was committed before the first run.

Forecasts are the US National Weather Service's National Blend of Models (NBM), as archived with
their run times by Iowa State University. Official highs come from the same archive.
"""

import io
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from algotrader import kalshi

CITIES = {  # Kalshi series: weather station
    "KXHIGHNY": "KNYC",
    "KXHIGHCHI": "KMDW",
    "KXHIGHMIA": "KMIA",
    "KXHIGHAUS": "KAUS",
    "KXHIGHDEN": "KDEN",
    "KXHIGHPHIL": "KPHL",
    "KXHIGHLAX": "KLAX",
    "KXHIGHTDC": "KDCA",
    "KXHIGHTSFO": "KSFO",
    "KXHIGHTDAL": "KDFW",
}
FORECAST_START = pd.Timestamp("2025-01-01", tz="UTC")  # forecast errors need no contract prices
START = pd.Timestamp("2026-01-01", tz="UTC")
TEST_START = pd.Timestamp("2026-07-01", tz="UTC")
TEST_MIDDLE = pd.Timestamp("2026-09-27", tz="UTC")
END = pd.Timestamp("2026-12-24", tz="UTC")

# Hours from the start of the contract's day (UTC) to each decision. Each uses the newest forecast
# run stamped at least RUN_AGE hours earlier, since runs appear an hour or two after their stamp.
# Older runs are stamped 01, 07, 13 and 19 UTC, and recent ones 00, 06, 12 and 18 UTC.
DECISIONS = {"afternoon before": -3, "evening before": 3, "overnight": 9, "morning": 15}
RUN_AGE = 2
OLDEST_RUN = 6
ARCHIVE = "https://mesonet.agron.iastate.edu"


# --- download -----------------------------------------------------------------------------------


def contract_day(ticker: str) -> pd.Timestamp:
    return pd.to_datetime(ticker.split("-")[1], format="%y%b%d", utc=True)


def list_markets(api: kalshi.Kalshi, series: str) -> pd.DataFrame:
    rows = {}
    for path, extra in (("/historical/markets", {}), ("/markets", {"status": "settled"})):
        cursor = None
        while True:
            page = {"cursor": cursor} if cursor else {}
            reply = api.get(path, series_ticker=series, limit=1000, **extra, **page)
            days = [contract_day(m["ticker"]) for m in reply["markets"]]
            for m, day in zip(reply["markets"], days, strict=True):
                if m["result"] in ("yes", "no") and START <= day < END:
                    rows[m["ticker"]] = {
                        "ticker": m["ticker"],
                        "series": series,
                        "day": day,
                        "open": kalshi._stamp(m["open_time"]),
                        "close": kalshi._stamp(m["close_time"]),
                        "floor": m.get("floor_strike"),
                        "cap": m.get("cap_strike"),
                        "type": m["strike_type"],
                        "yes": m["result"] == "yes",
                        "settled_high": pd.to_numeric(m.get("expiration_value"), errors="coerce"),
                        "volume": float(m.get("volume_fp") or 0),
                        "historical": path.startswith("/historical"),
                    }
            cursor = reply.get("cursor")
            if not cursor or min(days, default=START) < START:
                break
    return pd.DataFrame(rows.values())


def download_quotes(api: kalshi.Kalshi, markets: pd.DataFrame) -> pd.DataFrame:
    """Hourly prices, with the lowest and highest trade in each hour."""

    def one(market) -> list[tuple]:
        where = "/historical" if market.historical else f"/series/{market.series}"
        reply = api.get(
            f"{where}/markets/{market.ticker}/candlesticks",
            start_ts=market.open // 3600 * 3600,
            end_ts=market.close,
            period_interval=60,
        )
        return kalshi.candle_rows(market.ticker, reply["candlesticks"])

    with ThreadPoolExecutor(4) as pool:
        rows = [row for part in pool.map(one, markets.itertuples()) for row in part]
    return pd.DataFrame(rows, columns=["ticker", "time", "bid", "ask", "low", "high"])


def _fetch(path: str, **params) -> requests.Response:
    """The archive refuses fast use, so leave a pause before every request."""
    for attempt in range(10):
        time.sleep(3 + 10 * attempt)
        try:
            reply = requests.get(ARCHIVE + path, params=params, timeout=(15, 90))
        except requests.RequestException as error:
            print("Forecast archive:", type(error).__name__, flush=True)
            continue
        if reply.ok:
            return reply
        if reply.status_code != 429 and reply.status_code < 500:
            reply.raise_for_status()
        print("Forecast archive: status", reply.status_code, flush=True)
    raise RuntimeError(f"No answer from {ARCHIVE + path} {params}")


def download_forecasts(station: str) -> pd.DataFrame:
    """The forecast high and its uncertainty for every run. The day's high is stamped 00 UTC."""
    parts = []
    for month in pd.date_range(FORECAST_START, END, freq="6MS"):
        text = _fetch(
            "/cgi-bin/request/mos.py",
            station=station,
            model="NBS",
            sts=f"{month - pd.Timedelta(days=2):%Y-%m-%dT%H:%MZ}",
            ets=f"{month + pd.offsets.MonthBegin(6):%Y-%m-%dT%H:%MZ}",
            format="csv",
        ).text
        table = pd.read_csv(io.StringIO(text), low_memory=False)
        table["run"] = pd.to_datetime(table["runtime"], utc=True, format="ISO8601")
        valid = pd.to_datetime(table["ftime"], utc=True, format="ISO8601")
        table["day"] = valid - pd.Timedelta(days=1)
        table = table[(valid.dt.hour == 0) & table["txn"].notna()]
        parts.append(table[["run", "day", "txn", "xnd"]])
    return pd.concat(parts).drop_duplicates(["run", "day"]).assign(station=station)


def download_highs(station: str) -> pd.DataFrame:
    parts = []
    for year in range(FORECAST_START.year, END.year + 1):
        parts += _fetch("/json/cli.py", station=station, year=year).json()["results"]
    table = pd.DataFrame(parts)[["valid", "high"]]
    return pd.DataFrame(
        {
            "station": station,
            "day": pd.to_datetime(table["valid"], utc=True),
            "actual": pd.to_numeric(table["high"], errors="coerce"),
        }
    ).dropna()


def download(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)

    def forecasts() -> None:
        for station in CITIES.values():
            path = folder / f"forecast-{station}.pkl"
            if not path.exists():
                download_forecasts(station).to_pickle(path)
                download_highs(station).to_pickle(folder / f"actual-{station}.pkl")
                print(path.name, "saved", flush=True)

    def prices() -> None:
        api = kalshi.Kalshi()
        if not (folder / "markets.pkl").exists():
            pd.concat([list_markets(api, s) for s in CITIES]).to_pickle(folder / "markets.pkl")
        markets = pd.read_pickle(folder / "markets.pkl")
        for month, group in markets.groupby(markets["day"].dt.strftime("%Y-%m")):
            path = folder / f"quotes-{month}.pkl"
            if not path.exists():
                download_quotes(api, group).to_pickle(path)
                print(path.name, len(group), "contracts saved", flush=True)

    with ThreadPoolExecutor(2) as pool:
        for job in [pool.submit(forecasts), pool.submit(prices)]:
            job.result()


# --- the forecast -------------------------------------------------------------------------------


def line_up(forecasts: pd.DataFrame, highs: pd.DataFrame) -> pd.DataFrame:
    """One row per station, day and decision, with the forecast already published by then."""
    parts = []
    for name, hours in DECISIONS.items():
        age = forecasts["day"] + pd.Timedelta(hours=hours) - forecasts["run"]
        usable = (age >= pd.Timedelta(hours=RUN_AGE)) & (age <= pd.Timedelta(hours=OLDEST_RUN))
        part = forecasts[usable].sort_values("run").drop_duplicates(["station", "day"], keep="last")
        parts.append(part.assign(decision=name, decided=part["day"] + pd.Timedelta(hours=hours)))
    return pd.concat(parts).merge(highs, on=["station", "day"], how="left")


def fit_errors(table: pd.DataFrame) -> pd.DataFrame:
    """Each city's average error and each decision time's typical error, from the early period."""
    early = table[(table["day"] < TEST_START)].dropna(subset=["actual", "xnd"])
    error = early["actual"] - early["txn"]
    bias = error.groupby([early["station"], early["decision"]]).mean().rename("bias")
    left = error - bias.reindex(pd.MultiIndex.from_frame(early[["station", "decision"]])).to_numpy()
    # Half the published uncertainty of that day, half the city's own typical error.
    typical = (left**2).groupby([early["station"], early["decision"]]).mean().rename("typical")
    ratio = (left**2).groupby(early["decision"]).mean() / (early["xnd"] ** 2).groupby(
        early["decision"]
    ).mean()
    table = table.join(bias, on=["station", "decision"]).join(typical, on=["station", "decision"])
    published = table["xnd"] ** 2 * table["decision"].map(ratio)
    return table.assign(
        centre=table["txn"] + table["bias"], spread=np.sqrt((published + table["typical"]) / 2)
    )


def chance(table: pd.DataFrame) -> np.ndarray:
    """Chance that the high, a whole number of degrees, falls in the contract's range."""

    def below(limit: pd.Series) -> np.ndarray:
        x = (limit.astype(float) - table["centre"]) / table["spread"]
        return kalshi.normal_cdf(x.to_numpy(dtype=float))

    kind = table["type"]
    return np.select(
        [kind == "greater", kind == "less", kind == "between"],
        [
            1 - below(table["floor"] + 0.5),
            below(table["cap"] - 0.5),
            below(table["cap"] + 0.5) - below(table["floor"] - 0.5),
        ],
        default=np.nan,
    )


def prepare(markets: pd.DataFrame, quotes: pd.DataFrame, lined: pd.DataFrame) -> pd.DataFrame:
    quotes = quotes.sort_values(["ticker", "time"])
    following = quotes.groupby("ticker")
    quotes = quotes.assign(
        next_low=following["low"].shift(-1), next_high=following["high"].shift(-1)
    )[following["time"].shift(-1) == quotes["time"] + 3600]
    table = markets.assign(station=markets["series"].map(CITIES)).merge(
        lined.dropna(subset=["centre", "spread"]), on=["station", "day"]
    )
    table["time"] = table["decided"].map(lambda t: int(t.timestamp()))
    table = table.merge(quotes, on=["ticker", "time"])
    good = (table["bid"] > 0) & (table["ask"] < 1) & (table["ask"] > table["bid"])
    table = table[good & (table["ask"] - table["bid"] <= kalshi.MAX_SPREAD + 1e-9)].copy()
    table["mid"] = (table["bid"] + table["ask"]) / 2
    table["formula"] = chance(table)
    return table.dropna(subset="formula").reset_index(drop=True)


def run(folder: Path) -> dict:
    def read(name: str) -> pd.DataFrame:
        return pd.concat([pd.read_pickle(p) for p in sorted(folder.glob(name))])

    markets = pd.read_pickle(folder / "markets.pkl")
    highs = read("actual-*.pkl")
    lined = fit_errors(line_up(read("forecast-*.pkl"), highs))
    table = prepare(markets, read("quotes-*.pkl"), lined)
    early = (table["day"] < TEST_START).to_numpy()
    x, weights = kalshi.blend(table, table["formula"].to_numpy(), early)
    table["mix"] = 1 / (1 + np.exp(-x @ weights))

    settled = markets.assign(station=markets["series"].map(CITIES)).merge(
        highs, on=["station", "day"]
    )
    events = settled.drop_duplicates(["station", "day"])
    judged = kalshi.judge(table, TEST_START, TEST_MIDDLE)
    late = table[~early]
    return {
        **judged,
        "weights": dict(zip(["constant", "market", "formula"], weights.tolist(), strict=True)),
        "station_check": float((events["settled_high"] == events["actual"]).mean()),
        "rows_before_test": int(early.sum()),
        "median_volume": float(late.drop_duplicates("ticker")["volume"].median()),
        "loss_by_decision": {
            name: {
                c: float(kalshi.log_loss(g[c].to_numpy(), g["yes"].to_numpy(dtype=bool)).mean())
                for c in ("mid", "formula", "mix")
            }
            for name, g in late.groupby("decision")
        },
    }
