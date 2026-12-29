"""Trade the combined account on Alpaca's paper account, which uses pretend money.

Morning runs fetch prices. A run shortly before the close trades, with ordinary market orders:
Alpaca's paper accounts let most closing-auction orders expire unfilled. Targets come from the same
code as the backtest and use prices up to the day before.
Anything unexpected raises an error before an order is sent, and the next run tries again.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests

from . import data
from .combine import targets_for
from .config import BITCOIN
from .strategy import RULES

# The paper address is fixed on purpose. There is no setting that reaches a real-money account.
PAPER_URL = "https://paper-api.alpaca.markets/v2"
BITCOIN_ORDER_NAME = "BTC/USD"
NEW_YORK = ZoneInfo("America/New_York")
# Trading starts and stops this long before the close.
WINDOW_OPENS = timedelta(minutes=30)
WINDOW_ENDS = timedelta(minutes=3)
FILL_CHECKS = 12
SECONDS_BETWEEN_CHECKS = 5
MIN_TRADE = 25.0  # dollars
OFF_SWITCH = "OFF"

# Every problem reviewed so far. A new one stops trading until someone has looked at it.
REVIEWED_PROBLEMS = {
    "USO: moved -25.3% on 2020-03-09",
    "USO: moved -25.1% on 2020-04-21",
    "SLV: moved -28.5% on 2026-01-30",
    "BTCUSD: 21 missing days, first 2011-08-24",
    "BTCUSD: moved -42.9% on 2011-10-21",
    "BTCUSD: moved 30.4% on 2011-10-25",
    "BTCUSD: moved 30.1% on 2011-10-31",
    "BTCUSD: moved -26.3% on 2011-11-15",
    "BTCUSD: moved -39.9% on 2012-08-20",
    "BTCUSD: moved -29.3% on 2013-04-11",
    "BTCUSD: moved -48.5% on 2013-04-12",
    "BTCUSD: moved 32.1% on 2013-04-18",
    "BTCUSD: moved 40.1% on 2013-11-19",
    "BTCUSD: moved 31.7% on 2013-12-20",
    "BTCUSD: moved 26.9% on 2017-07-21",
    "BTCUSD: moved -39.1% on 2020-03-12",
}


class PaperError(Exception):
    """Something is not as expected, so nothing more is traded."""


@dataclass(frozen=True)
class Order:
    ticker: str
    side: str
    quantity: float

    def client_id(self, day: str) -> str:
        """The same for every attempt on a day, and Alpaca refuses an id it has seen before."""
        return f"algotrader-{day}-{self.ticker}"


class Alpaca:
    def __init__(self, key: str, secret: str, session: requests.Session | None = None):
        self.session = session or requests.Session()
        self.headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}

    def _call(self, method: str, path: str, **arguments):
        response = self.session.request(
            method, f"{PAPER_URL}/{path}", headers=self.headers, timeout=30, **arguments
        )
        if response.status_code in (401, 403) and method == "GET":
            raise PaperError("Alpaca refused the keys. Check that they are paper keys.")
        if not response.ok:
            raise PaperError(f"Alpaca answered {response.status_code}: {response.text[:300]}")
        return response.json()

    def account(self) -> dict:
        return self._call("GET", "account")

    def positions(self) -> dict[str, float]:
        return {
            p["symbol"].replace("/", ""): float(p["qty"]) for p in self._call("GET", "positions")
        }

    def trading_days(self, start: str, end: str) -> list[dict]:
        return self._call("GET", "calendar", params={"start": start, "end": end})

    def orders_since(self, start: str) -> list[dict]:
        return self._call(
            "GET", "orders", params={"status": "all", "after": start, "limit": 500, "nested": False}
        )

    def submit(self, order: Order, day: str) -> dict:
        bitcoin = order.ticker == BITCOIN
        return self._call(
            "POST",
            "orders",
            json={
                "symbol": BITCOIN_ORDER_NAME if bitcoin else order.ticker,
                "qty": f"{order.quantity:.4f}" if bitcoin else str(int(order.quantity)),
                "side": order.side,
                "type": "market",
                "time_in_force": "gtc" if bitcoin else "day",
                "client_order_id": order.client_id(day),
            },
        )


def plan_orders(
    weights: pd.Series, last_prices: pd.Series, equity: float, positions: dict[str, float]
) -> list[Order]:
    """Trades that move the account to its targets, sales first.

    ETFs trade in whole shares. Bitcoin trades in steps of 0.0001.
    """
    if (weights < 0).any() or weights.sum() > 1 + 1e-9:
        raise PaperError("Targets must be zero or more and add up to at most the whole account")
    if not last_prices[weights.index].gt(0).all() or not equity > 0:
        raise PaperError("A price or the account value is missing")
    unknown = set(positions) - set(weights.index)
    if unknown:
        raise PaperError(f"The account holds something the bot did not buy: {sorted(unknown)}")
    orders = []
    for ticker, weight in weights.items():
        held = positions.get(ticker, 0.0)
        if held < 0:
            raise PaperError(f"{ticker}: the account is short, which the bot never does")
        price = last_prices[ticker]
        decimals = 4 if ticker == BITCOIN else 0
        # Rounding down keeps the total at or under the account value.
        step = 10**decimals
        wanted = int(weight * equity / price * step + 1e-6) / step
        change = round(wanted - held, 9)
        if wanted == 0:
            quantity = held  # sell everything, however little is left
        else:
            quantity = int(abs(change) * step + 1e-6) / step
        if quantity == 0 or (wanted > 0 and quantity * price < MIN_TRADE):
            continue
        orders.append(Order(ticker, "buy" if change > 0 else "sell", quantity))
    return sorted(orders, key=lambda order: order.side, reverse=True)


def _last_day(path: Path) -> str:
    """The date on a price file's last line, or an empty string without a usable file."""
    if not path.exists():
        return ""
    return path.read_text().rstrip().rsplit("\n", 1)[-1].split(",")[0]


def latest_prices(folder: Path, token: str, expected_day: str) -> pd.DataFrame:
    """Fresh prices up to the last trading day, or an error if any are late or look wrong."""
    tickers = tuple(dict.fromkeys(t for rule in RULES.values() for t in rule.tickers))
    # Tiingo limits requests per hour. Keep what an earlier attempt today already saved.
    late = [ticker for ticker in tickers if _last_day(folder / f"{ticker}.csv") < expected_day]
    data.download(late, folder, token=token)
    frames = data.load(tickers, folder)
    problems = [p for p in data.find_problems(frames) if p not in REVIEWED_PROBLEMS]
    if problems:
        raise PaperError("New data problems to review: " + "; ".join(problems))
    prices = data.adjusted_closes(frames)
    if str(prices.index[-1].date()) != expected_day:
        raise PaperError(f"Prices end {prices.index[-1].date()}, expected {expected_day}")
    return prices


def run_day(broker: Alpaca, state: Path, get_prices, now: datetime, dry_run: bool = False) -> dict:
    """Trade once for today. Safe to run again: a finished day is skipped, and so is any order
    already sent. `get_prices` takes the last finished trading day and returns prices up to it."""
    now = now.astimezone(NEW_YORK)
    day = str(now.date())
    log = state / f"{day}.json"
    if (state / OFF_SWITCH).exists():
        return {"day": day, "status": "switched off"}
    if log.exists():
        return {"day": day, "status": "already done"}

    calendar = broker.trading_days(str(now.date() - timedelta(days=10)), day)
    if not calendar or calendar[-1]["date"] != day:
        return {"day": day, "status": "market closed today"}
    hour, minute = map(int, calendar[-1]["close"].split(":"))
    close = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if now > close - WINDOW_ENDS:
        return {"day": day, "status": "too late to trade today"}

    account = broker.account()
    if account["status"] != "ACTIVE" or account["trading_blocked"] or account["account_blocked"]:
        raise PaperError("Alpaca has blocked trading on this account")
    prices = get_prices(calendar[-2]["date"])
    weights = targets_for(prices, pd.Timestamp(day))
    # Adjusted and real prices are the same on the latest day.
    last = prices.iloc[-1]
    equity = float(account["equity"])
    positions = broker.positions()
    orders = plan_orders(weights, last, equity, positions)

    record = {
        "day": day,
        "status": "dry run" if dry_run else "done",
        "equity": equity,
        "targets": {t: round(w, 6) for t, w in weights.items() if w > 0},
        "positions_before": positions,
        "orders": [asdict(order) for order in orders],
    }
    if dry_run:
        return record
    if now < close - WINDOW_OPENS:
        # Everything up to here has been checked, and the prices are saved for the trading run.
        return record | {"status": "ready, waiting for the close"}

    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    sent = {order["client_order_id"] for order in broker.orders_since(midnight.isoformat())}
    refused = []
    for order in orders:
        if order.client_id(day) in sent:
            continue
        try:
            broker.submit(order, day)
        except PaperError as error:
            refused.append(f"{order.side} {order.quantity} {order.ticker}: {error}")
    if refused:
        # The day is not marked done, so the next run tries only the orders that are missing.
        raise PaperError("Orders not accepted: " + "; ".join(refused))
    record["not_filled"] = _wait_for_fills(broker, {o.client_id(day) for o in orders}, midnight)
    state.mkdir(parents=True, exist_ok=True)
    log.write_text(json.dumps(record, indent=1))
    return record


def _wait_for_fills(broker: Alpaca, names: set[str], since: datetime) -> list[str]:
    """Orders that are still not completely filled after a minute. The next day's run makes up for
    them, because it compares the targets with what the account really holds."""
    waiting = names
    for check in range(FILL_CHECKS):
        if check:
            time.sleep(SECONDS_BETWEEN_CHECKS)
        orders = broker.orders_since(since.isoformat())
        filled = {o["client_order_id"] for o in orders if o["status"] == "filled"}
        waiting = names - filled
        if not waiting:
            break
    return sorted(waiting)


def run_from_environment(state: Path, folder: Path, dry_run: bool = False) -> dict:
    missing = [
        name
        for name in ("ALPACA_KEY_ID", "ALPACA_SECRET_KEY", "TIINGO_API_KEY")
        if not os.environ.get(name)
    ]
    if missing:
        raise PaperError(f"Not set: {', '.join(missing)}")
    broker = Alpaca(os.environ["ALPACA_KEY_ID"].strip(), os.environ["ALPACA_SECRET_KEY"].strip())
    token = os.environ["TIINGO_API_KEY"].strip().removeprefix("Token ")

    def get_prices(expected_day: str) -> pd.DataFrame:
        return latest_prices(folder, token, expected_day)

    return run_day(broker, state, get_prices, datetime.now(NEW_YORK), dry_run)
