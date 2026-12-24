"""Can past call transcripts beat the prices of Kalshi's earnings-call word contracts?

Each contract pays $1 if a company says a given word on its next earnings call. Public prices only,
no orders. A word model learns from transcripts of calls before Kalshi listed any of these. It is
then mixed with the market price on calls before TEST_START and judged on calls after it.
Everything below was committed before any price was downloaded, and must not be loosened afterwards.
"""

import re
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from functools import cache
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from algotrader import kalshi

MODEL_END = pd.Timestamp("2025-02-01", tz="UTC")  # the word model never sees a later call
TEST_START = pd.Timestamp("2026-04-01", tz="UTC")
TEST_MIDDLE = pd.Timestamp("2026-08-01", tz="UTC")
END = pd.Timestamp("2026-12-24", tz="UTC")

HOURS_BEFORE = (168, 144, 120, 96, 72, 48, 24)  # when a trade may be decided
MARGINS = (0.02, 0.05, 0.08, 0.12)  # expected profit needed; chosen on the early calls
MAX_SPREAD = 0.25
SHARE_OF_VOLUME = 0.10  # of the contracts that others trade in the day after our order
MAX_CONTRACTS = 50

# Pass marks, all on calls from TEST_START on, filled one hour after the decision.
MIN_T = 3.0
MIN_TRADES = 300
MIN_DOLLARS = 500  # total profit at the limited size above: less is not worth the effort

DATASETS = {
    "old": "kurry/sp500_earnings_transcripts/resolve/main/parquet_files/part-0.parquet",
    "new": "Rogersurf/earnings-call-transcripts/resolve/main/transcripts_clean.parquet",
}
TICKERS = {
    "ADOBE": "ADBE", "ALIBABA": "BABA", "ARITZIA": "ATZ", "COINBASE": "COIN", "DEER": "DE",
    "DOCUSIGN": "DOCU", "DOLLARGENERAL": "DG", "GOOG": "GOOGL", "LUCID": "LCID", "TSMC": "TSM",
}  # fmt: skip


# --- download -----------------------------------------------------------------------------------


def company(series: str) -> str:
    name = re.sub(r"^KX(EARNINGSMENTION|MENTIONEARN|EARNIGNSMENTION)", "", series)
    return TICKERS.get(name, name)


def list_markets(api: kalshi.Kalshi) -> pd.DataFrame:
    listed = api.get("/series", category="Mentions")["series"]
    rows = {}
    for series in (s["ticker"] for s in listed if company(s["ticker"]) != s["ticker"]):
        for path, extra in (("/historical/markets", {}), ("/markets", {"status": "settled"})):
            cursor = None
            while True:
                page = {"cursor": cursor} if cursor else {}
                reply = api.get(path, series_ticker=series, limit=1000, **extra, **page)
                for m in reply["markets"]:
                    if m["result"] in ("yes", "no"):
                        rows[m["ticker"]] = {
                            "ticker": m["ticker"],
                            "series": series,
                            "event": m["event_ticker"],
                            "company": company(series),
                            "word": m["yes_sub_title"],
                            "open": kalshi._stamp(m["open_time"]),
                            "close": kalshi._stamp(m["close_time"]),
                            "yes": m["result"] == "yes",
                            "volume": float(m.get("volume_fp") or 0),
                            "historical": path.startswith("/historical"),
                        }
                cursor = reply.get("cursor")
                if not cursor:
                    break
    table = pd.DataFrame(rows.values())
    # Contracts close when the word is said or the call ends, so the middle one falls in the call.
    # Its hour is known in advance: companies announce their calls weeks ahead.
    table["call"] = table.groupby("event")["close"].transform("median") // 3600 * 3600 - 3600
    return table[table["call"] < END.timestamp()].reset_index(drop=True)


def download_quotes(api: kalshi.Kalshi, markets: pd.DataFrame) -> pd.DataFrame:
    """Hourly closing quotes and contracts traded over the nine days before each call."""

    def one(market) -> list[tuple]:
        where = "/historical" if market.historical else f"/series/{market.series}"
        reply = api.get(
            f"{where}/markets/{market.ticker}/candlesticks",
            start_ts=max(market.open // 3600 * 3600, market.call - 9 * 86400),
            end_ts=market.call,
            period_interval=60,
        )
        return [
            (
                market.ticker,
                int(c["end_period_ts"]),
                kalshi._number(c.get("yes_bid"), "close"),
                kalshi._number(c.get("yes_ask"), "close"),
                float(c.get("volume_fp") or c.get("volume") or 0),
            )
            for c in reply["candlesticks"]
        ]

    with ThreadPoolExecutor(4) as pool:
        rows = [row for part in pool.map(one, markets.itertuples()) for row in part]
    return pd.DataFrame(rows, columns=["ticker", "time", "bid", "ask", "traded"])


def download(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    api = kalshi.Kalshi()
    if not (folder / "markets.pkl").exists():
        list_markets(api).to_pickle(folder / "markets.pkl")
    markets = pd.read_pickle(folder / "markets.pkl")
    print(len(markets), "contracts on", markets["event"].nunique(), "calls", flush=True)
    for name, path in DATASETS.items():
        if not (folder / f"{name}.parquet").exists():
            reply = requests.get(f"https://huggingface.co/datasets/{path}", timeout=600)
            reply.raise_for_status()
            (folder / f"{name}.parquet").write_bytes(reply.content)
    markets = markets[markets["close"] - markets["open"] > 86400]
    for month, group in markets.groupby(
        pd.to_datetime(markets["call"], unit="s").dt.strftime("%Y-%m")
    ):
        path = folder / f"quotes-{month}.pkl"
        if not path.exists():
            download_quotes(api, group).to_pickle(path)
            print(path.name, len(group), "contracts saved", flush=True)


# --- counting words -----------------------------------------------------------------------------


def tokens(text: str) -> list[str]:
    text = re.sub(r"['’]s?\b", "", text.lower())
    return re.findall(r"[a-z0-9]+", text)


@cache
def parse_word(label: str) -> tuple[list[tuple[str, ...]], int]:
    """The phrases that count and how often one must be said, e.g. "AI / Robot (2+ times)"."""
    needed = re.search(r"(\d+)\+?\s*(?:times|x)", label, re.IGNORECASE)
    label = re.sub(
        r"\([^)]*(?:times|\dx)[^)]*\)|\b\d+\+?\s*times\b", "", label, flags=re.IGNORECASE
    )
    phrases = {tuple(tokens(part)) for part in re.split(r"\s*/\s*|\s+or\s+", label)}
    forms = set()
    for phrase in phrases - {()}:
        last = phrase[-1]
        endings = {last, last + "s", last + "es"}
        if last.endswith("y"):
            endings.add(last[:-1] + "ies")
        forms |= {(*phrase[:-1], end) for end in endings}
    return sorted(forms), int(needed[1]) if needed else 1


def company_speech(turns: list[tuple[str, str]]) -> str:
    """Leave out analysts: contracts count only the company and the operator."""
    introduced = " ".join(
        text.lower()
        for speaker, text in turns
        if re.search(r"question|line of|line from|go ahead", text[:2000], re.IGNORECASE)
        and ("operator" in speaker.lower() or len(text) < 600)
    )
    prepared = {speaker for speaker, text in turns[:6] if len(text) > 1500}
    kept = []
    for speaker, text in turns:
        name = speaker.lower().strip()
        analyst = name and "operator" not in name and name in introduced
        if not analyst or speaker in prepared:
            kept.append(text)
    return "\n".join(kept)


def split_turns(text: str) -> list[tuple[str, str]]:
    parts = re.split(r"(?m)^([A-Z][^\n:]{1,60}):[ \t]*(?:\n|$)", text)
    if len(parts) < 7:
        return [("", text)]
    return [("", parts[0]), *zip(parts[1::2], parts[2::2], strict=True)]


def _count(job: tuple) -> list[tuple]:
    calls, words = job
    lookup: dict[str, list] = {}
    for word, (forms, _) in words.items():
        for form in forms:
            lookup.setdefault(form[0], []).append((form, word))
    out = []
    for name, date, turns in calls:
        said = tokens(company_speech(turns))
        found = Counter()
        for i, token in enumerate(said):
            for form, word in lookup.get(token, ()):
                if len(form) == 1 or tuple(said[i : i + len(form)]) == form:
                    found[word] += 1
        out.append((name, date, len(said), dict(found)))
    return out


def read_transcripts(folder: Path):
    """Batches of (company, date, turns), the newer source only where the older one has no call."""
    import pyarrow.parquet as pq

    seen: dict[str, list] = {}
    for source in ("old", "new"):
        file = pq.ParquetFile(folder / f"{source}.parquet")
        columns = (
            ["symbol", "date", "structured_content"]
            if source == "old"
            else ["ticker", "call_date", "transcript_clean"]
        )
        for batch in file.iter_batches(300, columns=columns):
            calls = []
            for name, date, text in zip(*(batch.column(c).to_pylist() for c in columns)):
                day = pd.Timestamp(date, tz="UTC").floor("D")
                name = TICKERS.get(name, name)
                if any(abs(day - other) <= pd.Timedelta(days=10) for other in seen.get(name, ())):
                    continue
                if source == "old":
                    turns = [(t["speaker"] or "", t["text"] or "") for t in text or ()]
                else:
                    turns = split_turns(text or "")
                if sum(len(t) for _, t in turns) < 5000:
                    continue
                seen.setdefault(name, []).append(day)
                calls.append((name, day, turns))
            yield calls


def count_words(folder: Path, labels: list[str]) -> pd.DataFrame:
    """One row per call, with how often each listed label was said."""
    words = {label: parse_word(label) for label in labels}
    with ProcessPoolExecutor() as pool:
        rows = [
            row
            for part in pool.map(_count, ((b, words) for b in read_transcripts(folder)))
            for row in part
        ]
    return pd.DataFrame(rows, columns=["company", "date", "length", "counts"])


# --- the word model -----------------------------------------------------------------------------

FEATURES = [
    "last", "last_count", "share4", "share8", "recent", "mean4", "seen", "age", "peers",
    "peers_year", "needed",
]  # fmt: skip


class History:
    """What was known about a word at any time: past transcripts and past Kalshi results."""

    def __init__(self, calls: pd.DataFrame, markets: pd.DataFrame):
        calls = calls.sort_values("date")
        self.calls = {name: group for name, group in calls.groupby("company")}
        self.all_dates = calls["date"].map(lambda d: d.timestamp()).to_numpy()
        self.spoken: dict[str, np.ndarray] = {}
        self.all_counts = calls["counts"].tolist()
        self.results: dict[tuple, list] = {}
        for m in markets.sort_values("call").itertuples():
            self.results.setdefault((m.company, m.word), []).append((m.call, m.yes))

    def peers(self, word: str, needed: int, when: float) -> tuple[float, float]:
        """Share of all companies that said it over the last 120 days of transcripts, and year."""
        if word not in self.spoken:
            hits = np.array([c.get(word, 0) >= needed for c in self.all_counts], dtype=float)
            self.spoken[word] = np.concatenate([[0], np.cumsum(hits)])
        total = self.spoken[word]
        end = np.searchsorted(self.all_dates, when - 2 * 86400)
        last = self.all_dates[end - 1] if end else 0
        out = []
        for days in (120, 365):
            start = np.searchsorted(self.all_dates, last - days * 86400)
            out.append((total[end] - total[start] + 0.5) / (end - start + 1))
        return out[0], out[1]

    def features(self, name: str, word: str, when: float, skip: int = 0) -> dict:
        """Only calls at least two days before `when`. `skip` hides the latest ones."""
        needed = parse_word(word)[1]
        past = []
        if name in self.calls:
            group = self.calls[name]
            for date, counts in zip(group["date"], group["counts"], strict=True):
                if date.timestamp() < when - 2 * 86400:
                    n = counts.get(word, 0)
                    past.append((date.timestamp(), float(n >= needed), n / needed))
        for call, yes in self.results.get((name, word), ()):
            if call < when - 86400 and all(abs(call - p[0]) > 10 * 86400 for p in past):
                past.append((call, float(yes), float(yes)))
        past = sorted(past)[: len(past) - skip][-12:]
        peers, peers_year = self.peers(word, needed, when)
        row = dict.fromkeys(FEATURES, np.nan) | {
            "seen": len(past), "peers": peers, "peers_year": peers_year, "needed": needed,
        }  # fmt: skip
        if past:
            said = np.array([p[1] for p in past])
            often = np.array([p[2] for p in past])
            fade = 0.7 ** np.arange(len(past))[::-1]
            row |= {
                "last": said[-1],
                "last_count": np.log1p(often[-1]),
                "share4": said[-4:].mean(),
                "share8": said[-8:].mean(),
                "recent": (said @ fade + 0.5) / (fade.sum() + 1),
                "mean4": np.log1p(often[-4:].mean()),
                "age": (when - past[-1][0]) / 86400,
            }
        return row


def train_word_model(history: History, markets: pd.DataFrame, seed: int = 0):
    """Learn from the listed companies' and words' calls before Kalshi listed them."""
    from sklearn.ensemble import HistGradientBoostingClassifier

    known = markets[markets["call"] < TEST_START.timestamp()]
    rng = np.random.default_rng(seed)
    rows, said = [], []
    for name, word in known[["company", "word"]].drop_duplicates().itertuples(index=False):
        if name not in history.calls:
            continue
        needed = parse_word(word)[1]
        group = history.calls[name]
        for date, counts in zip(group["date"], group["counts"], strict=True):
            if date < MODEL_END and date.year >= 2010:
                # Predicted three days ahead. Hide recent calls at times, as in the test period.
                skip = int(rng.choice([0, 1, 2], p=[0.6, 0.25, 0.15]))
                rows.append(history.features(name, word, date.timestamp() - 3 * 86400, skip))
                said.append(counts.get(word, 0) >= needed)
    model = HistGradientBoostingClassifier(
        learning_rate=0.05, max_iter=300, max_leaf_nodes=15, min_samples_leaf=200,
        l2_regularization=1.0, random_state=seed,
    )  # fmt: skip
    model.fit(pd.DataFrame(rows)[FEATURES].to_numpy(float), np.array(said))
    return model, len(rows)


# --- prices and trades --------------------------------------------------------------------------


def line_up(markets: pd.DataFrame, quotes: pd.DataFrame) -> pd.DataFrame:
    """One row per contract and decision, with that hour's quote and the next hour's to fill at."""
    quotes = quotes.sort_values("time")
    quotes = quotes.assign(total=quotes.groupby("ticker")["traded"].cumsum())
    table = pd.concat(
        [markets.assign(before=h, time=markets["call"] - h * 3600) for h in HOURS_BEFORE]
    )
    table = table[table["time"] > table["open"]].sort_values("time")
    names = ["ticker", "time", "bid", "ask", "total"]
    for prefix, delay in (("", 0), ("fill_", 3600), ("day_", 90000)):
        part = table[["ticker", "time"]].assign(row=np.arange(len(table)))
        part["time"] += delay
        # Hours without any change may be missing, so carry the last quote for up to a day.
        found = pd.merge_asof(
            part, quotes[names], on="time", by="ticker", tolerance=86400
        ).sort_values("row")
        for column in ("bid", "ask", "total"):
            table[prefix + column] = found[column].to_numpy()
    table["traded_after"] = (table["day_total"] - table["fill_total"]).fillna(0.0)
    good = (table["bid"] > 0) & (table["ask"] < 1) & (table["ask"] > table["bid"])
    table = table[good & (table["ask"] - table["bid"] <= MAX_SPREAD + 1e-9)].copy()
    table["mid"] = (table["bid"] + table["ask"]) / 2
    return table.reset_index(drop=True)


def trade(table: pd.DataFrame, chance: str, margin: float, fill: str = "fill_") -> pd.DataFrame:
    """The first decision per contract that promises more than `margin` after spread and fee."""

    def cost(price):
        return price + kalshi.FEE * price * (1 - price)

    p = table[chance]
    gain_yes = p - cost(table["ask"])
    gain_no = 1 - p - cost(1 - table["bid"])
    yes_side = gain_yes >= gain_no
    price = np.where(yes_side, table[fill + "ask"], 1 - table[fill + "bid"])
    won = np.where(yes_side, table["yes"], ~table["yes"].astype(bool)).astype(float)
    found = table.assign(
        side=np.where(yes_side, "yes", "no"), price=price, profit=won - cost(price)
    )
    found = found[np.maximum(gain_yes, gain_no) > margin].sort_values("time")
    found = found.drop_duplicates("ticker")
    return found[found["price"].between(0.01, 0.99)]  # no quote an hour later: no trade


def score(trades: pd.DataFrame) -> dict:
    """Profit per contract. Words on one call are not independent, so calls are the evidence."""
    if len(trades) < 2 or trades["event"].nunique() < 2:
        return {"trades": len(trades), "profit": 0.0, "error": np.nan, "t": 0.0}
    mean = trades["profit"].mean()
    per_call = (trades["profit"] - mean).groupby(trades["event"]).sum()
    n = len(per_call)
    error = float(np.sqrt((per_call**2).sum() * n / (n - 1)) / len(trades))
    size = np.minimum(np.floor(trades["traded_after"] * SHARE_OF_VOLUME), MAX_CONTRACTS)
    return {
        "trades": len(trades),
        "calls": n,
        "profit": float(mean),
        "error": error,
        "t": float(mean / error),
        "won": float((trades["profit"] > 0).mean()),
        "price": float(trades["price"].mean()),
        "median_size": float(size.median()),
        "dollars": float((size * trades["profit"]).sum()),
        "staked": float((size * trades["price"]).sum()),
    }


def mix(table: pd.DataFrame, columns: list[str], fit: np.ndarray) -> np.ndarray:
    x = np.column_stack(
        [np.ones(len(table)), *(kalshi._logit(table[c].to_numpy(float)) for c in columns)]
    )
    weights = kalshi.fit_logistic(x[fit], table["yes"].to_numpy(dtype=bool)[fit])
    return 1 / (1 + np.exp(-x @ weights))


def judge(table: pd.DataFrame) -> dict:
    """`table` has the market's `mid` and the word model's `formula` for every decision."""
    start = TEST_START.timestamp()
    early = (table["call"] < start).to_numpy()
    fold = pd.util.hash_array(table["event"].to_numpy(dtype=object)) % 5
    out = {}
    for name, columns in (("model", ["mid", "formula"]), ("price only", ["mid"])):
        guess = np.full(len(table), np.nan)
        for k in range(5):  # early calls are predicted by weights fitted on other early calls
            hold = early & (fold == k)
            guess[hold] = mix(table, columns, early & (fold != k))[hold]
        guess[~early] = mix(table, columns, early)[~early]
        judged = table.assign(chance=guess)
        tries = {m: score(trade(judged[early], "chance", m)) for m in MARGINS}
        margin = max(tries, key=lambda m: tries[m]["t"])
        late = judged[~early]
        trades = trade(late, "chance", margin)
        first = trades["call"] < TEST_MIDDLE.timestamp()
        loss = {
            c: float(kalshi.log_loss(late[c].to_numpy(), late["yes"].to_numpy(bool)).mean())
            for c in ("mid", "chance")
        }
        out[name] = {
            "margin": margin,
            "early": tries[margin],
            "test": score(trades),
            "first_half": score(trades[first]),
            "second_half": score(trades[~first]),
            "yes_side": score(trades[trades["side"] == "yes"]),
            "no_side": score(trades[trades["side"] == "no"]),
            "filled_at_once": score(trade(late, "chance", margin, fill="")),
            "loss": loss,
        }
    test = out["model"]["test"]
    halves = [out["model"][half]["profit"] for half in ("first_half", "second_half")]
    out["pass"] = bool(
        test["t"] >= MIN_T
        and test["trades"] >= MIN_TRADES
        and min(halves) > 0
        and test["dollars"] >= MIN_DOLLARS
    )
    return out


def label_check(calls: pd.DataFrame, markets: pd.DataFrame) -> dict:
    """How often our count agrees with Kalshi's result, on early calls that have a transcript."""
    early = markets[markets["call"] < TEST_START.timestamp()]
    rows = []
    for name, group in early.groupby("company"):
        dated = calls[calls["company"] == name]
        for m in group.itertuples():
            near = dated[(dated["date"] - pd.Timestamp(m.call, unit="s", tz="UTC")).abs()
                         <= pd.Timedelta(days=2)]  # fmt: skip
            if len(near):
                ours = near["counts"].iloc[0].get(m.word, 0) >= parse_word(m.word)[1]
                rows.append((ours, m.yes, m.word))
    found = pd.DataFrame(rows, columns=["ours", "kalshi", "word"])
    wrong = found[found["ours"] != found["kalshi"]]
    return {
        "contracts": len(found),
        "agree": float((found["ours"] == found["kalshi"]).mean()) if len(found) else None,
        "missed": int((wrong["kalshi"]).sum()),
        "extra": int((~wrong["kalshi"].astype(bool)).sum()),
        "often_wrong": wrong["word"].value_counts().head(12).to_dict(),
    }


def add_formula(table: pd.DataFrame, history: History, model) -> pd.DataFrame:
    rows = [
        history.features(name, word, float(when))
        for name, word, when in table[["company", "word", "time"]].itertuples(index=False)
    ]
    x = pd.DataFrame(rows)[FEATURES].to_numpy(float)
    return table.assign(formula=model.predict_proba(x)[:, 1])


def run(folder: Path) -> dict:
    markets = pd.read_pickle(folder / "markets.pkl")
    quotes = pd.concat([pd.read_pickle(p) for p in sorted(folder.glob("quotes-*.pkl"))])
    if not (folder / "counts.pkl").exists():
        count_words(folder, sorted(markets["word"].unique())).to_pickle(folder / "counts.pkl")
    calls = pd.read_pickle(folder / "counts.pkl")
    history = History(calls, markets)
    model, learned = train_word_model(history, markets)
    table = add_formula(line_up(markets, quotes), history, model)
    return {
        **judge(table),
        "labels": label_check(calls, markets),
        "learned_from": learned,
        "contracts": {
            "early": int(table.loc[table["call"] < TEST_START.timestamp(), "ticker"].nunique()),
            "test": int(table.loc[table["call"] >= TEST_START.timestamp(), "ticker"].nunique()),
        },
    }
