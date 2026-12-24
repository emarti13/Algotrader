"""Can a simple formula beat the prices of Kalshi's 15-minute and hourly Bitcoin contracts?

Everything here reads public prices. Nothing places an order. The rules and pass marks below were
committed before the first run on real prices and must not be loosened afterwards.
"""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import requests

API = "https://external-api.kalshi.com/trade-api/v2"
START = pd.Timestamp("2026-07-01", tz="UTC")
TEST_START = pd.Timestamp("2026-10-01", tz="UTC")  # settings are fitted before, judged after
TEST_MIDDLE = pd.Timestamp("2026-11-12", tz="UTC")
END = pd.Timestamp("2026-12-24", tz="UTC")
SERIES = {"KXBTC15M": 900, "KXBTCD": 3600}  # contract length in seconds
STRIKES = 3  # hourly strikes kept: the closest to Bitcoin's price when the hour starts

EDGE = 0.02  # an order needs this much expected profit per $1 contract, after fees
SLIPPAGE = 0.01
FEE = 0.07  # taker fee: FEE * price * (1 - price). Makers pay nothing on these series.
MAX_SPREAD = 0.10

# Pass marks, per contract length, on the held-out period only.
MIN_T = 3.0  # stricter than the usual 2, because many ideas were tried before this one
MIN_FILLS = 300


# --- download -----------------------------------------------------------------------------------


class Kalshi:
    """Read-only client. Kalshi allows about five requests a second without a login."""

    def __init__(self, per_second: float = 4):
        self.gap, self.next, self.lock = 1 / per_second, 0.0, threading.Lock()
        self.session = requests.Session()

    def get(self, path: str, **params) -> dict:
        for attempt in range(12):
            with self.lock:
                wait = self.next - time.monotonic()
                self.next = max(self.next, time.monotonic()) + self.gap
            time.sleep(max(wait, 0))
            try:
                reply = self.session.get(API + path, params=params, timeout=30)
            except requests.RequestException:
                time.sleep(min(2**attempt, 60))
                continue
            if reply.status_code == 429 or reply.status_code >= 500:
                time.sleep(min(2**attempt, 60))
                continue
            reply.raise_for_status()
            return reply.json()
        raise RuntimeError(f"Kalshi did not answer {path}")


def _stamp(text: str) -> int:
    return int(pd.Timestamp(text).timestamp())


def list_markets(api: Kalshi, series: str) -> pd.DataFrame:
    """Settled contracts that ran for exactly the series' usual length."""
    rows = {}
    for path, extra in (("/historical/markets", {}), ("/markets", {"status": "settled"})):
        cursor = None
        while True:
            page = {"cursor": cursor} if cursor else {}
            reply = api.get(path, series_ticker=series, limit=1000, **extra, **page)
            for m in reply["markets"]:
                opened, closed = _stamp(m["open_time"]), _stamp(m["close_time"])
                if m["result"] not in ("yes", "no") or m.get("floor_strike") is None:
                    continue
                if closed - opened == SERIES[series]:
                    rows[m["ticker"]] = (
                        m["ticker"],
                        series,
                        opened,
                        closed,
                        float(m["floor_strike"]),
                        m["result"] == "yes",
                        path.startswith("/historical"),
                    )
            cursor = reply.get("cursor")
            oldest = min((_stamp(m["close_time"]) for m in reply["markets"]), default=0)
            if not cursor or oldest < START.timestamp():
                break
    columns = ["ticker", "series", "open", "close", "strike", "yes", "historical"]
    table = pd.DataFrame(rows.values(), columns=columns)
    inside = (table["open"] >= START.timestamp()) & (table["close"] <= END.timestamp())
    return table[inside].sort_values(["close", "strike"]).reset_index(drop=True)


def nearest_strikes(hourly: pd.DataFrame, quarter: pd.DataFrame) -> pd.DataFrame:
    """Keep the strikes nearest to the price at the start of the hour, which is known by then."""
    start_price = quarter.set_index("open")["strike"]
    table = hourly.assign(start=hourly["open"].map(start_price)).dropna(subset="start")
    distance = (table["strike"] - table["start"]).abs()
    kept = distance.groupby(table["close"]).rank(method="first") <= STRIKES
    return table[kept].drop(columns="start").reset_index(drop=True)


def _number(group: dict | None, name: str) -> float:
    value = (group or {}).get(f"{name}_dollars", (group or {}).get(name))
    return float("nan") if value is None else float(value)


def candle_rows(ticker: str, candles: list[dict]) -> list[tuple]:
    return [
        (
            ticker,
            int(c["end_period_ts"]),
            _number(c.get("yes_bid"), "close"),
            _number(c.get("yes_ask"), "close"),
            _number(c.get("price"), "low"),
            _number(c.get("price"), "high"),
        )
        for c in candles
    ]


def batches(markets: pd.DataFrame, limit: int = 10_000) -> list[pd.DataFrame]:
    """Split so that contracts times minutes covered stays within Kalshi's limit per request."""
    markets = markets.sort_values(["close", "strike"])
    groups, first = [], 0
    for i in range(1, len(markets) + 1):
        wider = markets.iloc[first : i + 1]
        minutes = (wider["close"].max() - wider["open"].min()) / 60 + 1
        if i == len(markets) or len(wider) * minutes > limit or len(wider) > 100:
            groups.append(markets.iloc[first:i])
            first = i
    return groups


def download_quotes(api: Kalshi, markets: pd.DataFrame) -> pd.DataFrame:
    def one(market) -> list[tuple]:
        reply = api.get(
            f"/historical/markets/{market.ticker}/candlesticks",
            start_ts=market.open,
            end_ts=market.close,
            period_interval=1,
        )
        return candle_rows(market.ticker, reply["candlesticks"])

    def many(group: pd.DataFrame) -> list[tuple]:
        reply = api.get(
            "/markets/candlesticks",
            market_tickers=",".join(group["ticker"]),
            start_ts=int(group["open"].min()),
            end_ts=int(group["close"].max()),
            period_interval=1,
        )
        return [
            r for m in reply["markets"] for r in candle_rows(m["market_ticker"], m["candlesticks"])
        ]

    old = markets["historical"].astype(bool)
    with ThreadPoolExecutor(4) as pool:
        parts = list(pool.map(one, markets[old].itertuples()))
        parts += list(pool.map(many, batches(markets[~old]))) if (~old).any() else []
    rows = [row for part in parts for row in part]
    return pd.DataFrame(rows, columns=["ticker", "time", "bid", "ask", "low", "high"])


def bitcoin_bars(rows: list[dict]) -> pd.DataFrame:
    """`time` is the moment a bar ends, when its values are first known."""
    bars = pd.DataFrame(rows)
    seconds = pd.to_datetime(bars["date"], utc=True).map(lambda t: int(t.timestamp()))
    return pd.DataFrame(
        {
            "time": seconds + 60,
            "close": bars["close"],
            "average": bars["volumeNotional"] / bars["volume"],
        }
    )


def bot_needs_tiingo(now: pd.Timestamp) -> bool:
    return now.weekday() < 5 and 9 <= now.hour + now.minute / 60 < 12.5


def download_bitcoin(folder: Path, key: str) -> None:
    """One-minute prices, saved every three days.

    Tiingo's free plan allows 50 requests an hour and the paper trading bot needs the same key, so
    this waits while one of the bot's weekday runs (10:17 and 12:17 New York time) is near.
    """
    folder.mkdir(exist_ok=True)
    for day in pd.date_range(START - pd.Timedelta(days=2), END, freq="3D", inclusive="left"):
        path = folder / f"{day:%Y-%m-%d}.pkl"
        after = min(day + pd.Timedelta(days=3), END)
        while not path.exists():
            if bot_needs_tiingo(pd.Timestamp.now(tz="America/New_York")):
                time.sleep(600)
                continue
            reply = requests.get(
                "https://api.tiingo.com/tiingo/crypto/prices",
                params={
                    "tickers": "btcusd",
                    "resampleFreq": "1min",
                    "startDate": f"{day:%Y-%m-%dT%H:%M:%S}",
                    "endDate": f"{after:%Y-%m-%dT%H:%M:%S}",
                },
                headers={"Authorization": f"Token {key}"},
                timeout=60,
            )
            if reply.status_code == 429:
                print("Tiingo's hourly limit is used up, waiting", flush=True)
                time.sleep(600)
                continue
            reply.raise_for_status()
            bitcoin_bars(reply.json()[0]["priceData"]).to_pickle(path)
            time.sleep(5)


def download(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    api = Kalshi()
    if not (folder / "markets.pkl").exists():
        quarter = list_markets(api, "KXBTC15M")
        hourly = nearest_strikes(list_markets(api, "KXBTCD"), quarter)
        pd.concat([quarter, hourly], ignore_index=True).to_pickle(folder / "markets.pkl")
    markets = pd.read_pickle(folder / "markets.pkl")
    week = pd.to_datetime(markets["close"], unit="s").dt.strftime("%G-%V")
    for name, group in markets.groupby(week):
        path = folder / f"quotes-{name}.pkl"
        if not path.exists():  # an interrupted download carries on from here
            download_quotes(api, group).to_pickle(path)
            print(path.name, "saved", flush=True)


# --- the formula --------------------------------------------------------------------------------


def normal_cdf(x: np.ndarray) -> np.ndarray:
    """Standard normal distribution, accurate to about 1e-7 (Abramowitz and Stegun 26.2.17)."""
    size = np.abs(x)
    t = 1 / (1 + 0.2316419 * size)
    poly = t * (
        0.319381530 + t * (-0.356563782 + t * (1.781477937 + t * (-1.821255978 + t * 1.330274429)))
    )
    upper = np.exp(-size * size / 2) / np.sqrt(2 * np.pi) * poly
    return np.where(x >= 0, 1 - upper, upper)


def prepare(markets: pd.DataFrame, quotes: pd.DataFrame, bitcoin: pd.DataFrame) -> pd.DataFrame:
    """One row per contract and minute, holding only what was known at that minute."""
    minutes = np.arange(bitcoin["time"].min(), bitcoin["time"].max() + 60, 60)
    bars = bitcoin.set_index("time").reindex(minutes)
    price = bars["close"].ffill(limit=2)
    squares = np.log(price).diff() ** 2 / 60
    variance = (
        squares.rolling(60, min_periods=45).mean() + squares.rolling(1440, min_periods=1200).mean()
    ) / 2

    # Kalshi settles on the BRTI index, Tiingo blends exchanges. Each 15-minute contract's target is
    # the index's average over the minute before it opened, so the gap can be measured as we go.
    quarter = markets[markets["series"] == "KXBTC15M"].sort_values("open")
    average = quarter["open"].map(bars["average"])
    gap = np.log(quarter["strike"] / average).rolling(8, min_periods=4).median()
    gap.index = quarter["open"].to_numpy()

    table = quotes.merge(markets, on="ticker").sort_values(["ticker", "time"])
    for name in ("low", "high"):  # trades in the following minute, used only to decide fills
        table[f"next_{name}"] = table.groupby("ticker")[name].shift(-1)
    follows = table.groupby("ticker")["time"].shift(-1) == table["time"] + 60
    left = table["close"] - table["time"]
    mid_ok = (table["bid"] > 0) & (table["ask"] < 1) & (table["ask"] > table["bid"])
    table = table[
        follows
        & mid_ok
        & (table["ask"] - table["bid"] <= MAX_SPREAD + 1e-9)
        & (left >= 120)
        & (table["time"] >= table["open"] + 60)
    ].copy()
    index = price.reindex(table["time"]).to_numpy() * np.exp(
        gap.reindex(table["time"] // 900 * 900).to_numpy()
    )
    # The result is a 60-second average: its variance is that of the wait plus a third of a minute.
    seconds = table["close"] - table["time"] - 60 + 20
    spread = np.sqrt(variance.reindex(table["time"]).to_numpy() * seconds)
    table["z"] = np.log(index / table["strike"]) / spread
    table["mid"] = (table["bid"] + table["ask"]) / 2
    table["day"] = pd.to_datetime(table["close"], unit="s", utc=True).dt.floor("D")
    return table.dropna(subset="z").reset_index(drop=True)


def log_loss(chance: np.ndarray, yes: np.ndarray) -> np.ndarray:
    chance = np.clip(chance, 0.001, 0.999)
    return -np.where(yes, np.log(chance), np.log(1 - chance))


def _logit(chance: np.ndarray) -> np.ndarray:
    chance = np.clip(chance, 0.001, 0.999)
    return np.log(chance / (1 - chance))


def fit_logistic(x: np.ndarray, yes: np.ndarray) -> np.ndarray:
    weights = np.zeros(x.shape[1])
    for _ in range(50):
        chance = 1 / (1 + np.exp(-x @ weights))
        curve = (x * (chance * (1 - chance))[:, None]).T @ x + 1e-6 * np.eye(x.shape[1])
        step = np.linalg.solve(curve, x.T @ (yes - chance))
        weights += step
        if np.abs(step).max() < 1e-9:
            break
    return weights


def blend(table: pd.DataFrame, formula: np.ndarray, early: np.ndarray):
    """Weights of a constant, the market price and the formula, fitted on the early rows."""
    x = np.column_stack([np.ones(len(table)), _logit(table["mid"].to_numpy()), _logit(formula)])
    return x, fit_logistic(x[early], table["yes"].to_numpy(dtype=bool)[early])


def add_forecasts(table: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Fit on the early period: one volatility scale, then a mix of formula and market price."""
    early = (table["day"] < TEST_START).to_numpy()
    z, yes = table["z"].to_numpy(), table["yes"].to_numpy(dtype=bool)
    scales = np.arange(0.5, 2.01, 0.05)
    losses = [log_loss(normal_cdf(z[early] / s), yes[early]).mean() for s in scales]
    scale = float(scales[int(np.argmin(losses))])
    formula = normal_cdf(z / scale)
    x, weights = blend(table, formula, early)
    mix = 1 / (1 + np.exp(-x @ weights))
    fitted = {"scale": scale, "constant": weights[0], "market": weights[1], "formula": weights[2]}
    return table.assign(formula=formula, mix=mix), fitted


# --- trading ------------------------------------------------------------------------------------


def simulate(table: pd.DataFrame, style: str) -> pd.DataFrame:
    """At most one contract bought and one sold per market, each held to the result.

    taker: pays the quoted price plus slippage and the fee.
    maker: leaves an order for a minute, no better than the best quote. It counts as filled only if
    a trade then happens at a strictly worse price, so everyone at our price was filled first.
    maker-touch: counts a trade at our own price as a fill. Too generous, shown for comparison.
    """
    mix, yes = table["mix"], table["yes"].astype(float)
    trades = []
    for side in ("buy", "sell"):
        buying = side == "buy"
        if style == "taker":
            price = table["ask"] + SLIPPAGE if buying else table["bid"] - SLIPPAGE
            fee = FEE * price * (1 - price)
            gain = mix - price if buying else price - mix
            filled = (gain - fee > EDGE) & price.between(0.01, 0.99)
        else:
            fee = 0.0
            if buying:
                price = np.minimum(table["bid"], np.floor((mix - EDGE) * 100 + 1e-9) / 100)
                through = table["next_low"] - price
            else:
                price = np.maximum(table["ask"], np.ceil((mix + EDGE) * 100 - 1e-9) / 100)
                through = price - table["next_high"]
            reached = through <= 1e-9 if style == "maker-touch" else through < -1e-9
            filled = reached & price.between(0.01, 0.99)
        profit = (yes - price if buying else price - yes) - fee
        found = table.assign(price=price, profit=profit, side=side)[filled]
        trades.append(found.sort_values("time").drop_duplicates("ticker"))
    return pd.concat(trades)[["ticker", "side", "day", "time", "price", "profit"]]


# --- judging ------------------------------------------------------------------------------------


def t_stat(daily: pd.Series) -> float:
    spread = daily.std()
    return float(daily.mean() / spread * np.sqrt(len(daily))) if spread > 0 else 0.0


def judge(
    table: pd.DataFrame, start: pd.Timestamp = TEST_START, middle: pd.Timestamp = TEST_MIDDLE
) -> dict:
    """Days are the unit of evidence: minutes and contracts within a day are not independent."""
    late = table[table["day"] >= start]
    yes = late["yes"].to_numpy(dtype=bool)
    loss = pd.DataFrame(
        {name: log_loss(late[name].to_numpy(), yes) for name in ("mid", "formula", "mix")}
    ).assign(day=late["day"].to_numpy())
    daily = loss.groupby("day").mean()
    out = {
        "days": len(daily),
        "contracts": int(late["ticker"].nunique()),
        "rows": len(late),
        "loss": {name: float(daily[name].mean()) for name in ("mid", "formula", "mix")},
        "t_formula": t_stat(daily["mid"] - daily["formula"]),
        "t_mix": t_stat(daily["mid"] - daily["mix"]),
        "styles": {},
    }
    for style in ("taker", "maker", "maker-touch"):
        trades = simulate(late, style)
        per_day = trades.groupby("day")["profit"].sum().reindex(daily.index, fill_value=0.0)
        first = trades["day"] < middle
        halves = [float(trades.loc[part, "profit"].sum()) for part in (first, ~first)]
        result = {
            "fills": len(trades),
            "profit": float(trades["profit"].mean()) if len(trades) else 0.0,
            "t": t_stat(per_day),
            "halves": halves,
            "worst_day": float(per_day.min()),
        }
        result["pass"] = bool(
            style != "maker-touch"
            and result["t"] >= MIN_T
            and result["fills"] >= MIN_FILLS
            and min(halves) > 0
        )
        out["styles"][style] = result
    out["pass"] = out["t_mix"] >= MIN_T and any(s["pass"] for s in out["styles"].values())
    return out


def run(folder: Path) -> dict:
    markets = pd.read_pickle(folder / "markets.pkl")
    quotes = pd.concat([pd.read_pickle(p) for p in sorted(folder.glob("quotes-*.pkl"))])
    bitcoin = pd.concat([pd.read_pickle(p) for p in sorted((folder / "bitcoin").glob("*.pkl"))])
    bitcoin = bitcoin.drop_duplicates("time").sort_values("time")
    results = {}
    # Compared with Kalshi's targets from July to September, Tiingo's bars look up to half a minute
    # ahead of their time stamps, which would show the formula the future. So a pass must also hold
    # with every Bitcoin price one minute late. Added before anyone looked at the held-out period.
    for name, delay in (("as stamped", 0), ("one minute late", 60)):
        table = prepare(markets, quotes, bitcoin.assign(time=bitcoin["time"] + delay))
        for series in SERIES:
            part, fitted = add_forecasts(table[table["series"] == series].reset_index(drop=True))
            results.setdefault(series, {})[name] = {"fitted": fitted, **judge(part)}
    for versions in results.values():
        versions["pass"] = all(v["pass"] for v in versions.values())
    return results
