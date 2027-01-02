"""Command line: download prices, check them, run the backtest."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

from . import combine, data
from .evaluate import Evaluation, evaluate, merge_trials, try_versions
from .strategy import BATCH, RULES


def report(title: str, setting_name: str, result: Evaluation, fingerprint: str) -> str:
    lines = [
        f"# {title}: {'PASS' if result.passed else 'FAIL'}",
        "",
        f"{result.start.date()} to {result.end.date()}, after costs. Price data `{fingerprint}`.",
        "",
        "| Check | Result | Detail |",
        "| --- | --- | --- |",
    ]
    lines += [
        f"| {c.name} | {'pass' if c.passed else 'FAIL'} | {c.detail} |" for c in result.checks
    ]
    lines += [
        "",
        "| Portfolio | Return a year | Volatility | Worst fall | Sharpe |",
        "| --- | --- | --- | --- | --- |",
    ]
    lines += [
        f"| {name} | {r.annual_return:.1%} | {r.volatility:.1%} | {r.max_drawdown:.1%} "
        f"| {r.sharpe:.2f} |"
        for name, r in result.summary.iterrows()
    ]
    lines += ["", f"| {setting_name} | Sharpe |", "| --- | --- |"]
    lines += [f"| {setting} | {value:.2f} |" for setting, value in result.nearby.items()]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="algotrader")
    parser.add_argument("command", choices=["download", "check", "backtest", "combine"])
    parser.add_argument("--rule", nargs="+", choices=list(RULES), default=list(BATCH))
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--results", type=Path, default=Path("results"))
    parser.add_argument(
        "--accept-data-problems",
        action="store_true",
        help="run the backtest although the data checks found problems, once you have reviewed them",
    )
    args = parser.parse_args(argv)
    rules = [RULES[name] for name in (RULES if args.command == "combine" else args.rule)]
    tickers = tuple(dict.fromkeys(t for rule in rules for t in rule.tickers))
    try:
        if args.command == "download":
            data.download(tickers, args.data)
        frames = data.load(tickers, args.data)
    except data.DataError as error:
        print(error, file=sys.stderr)
        return 2

    problems = data.find_problems(frames)
    for problem in problems:
        print("Data problem:", problem, file=sys.stderr)
    if args.command in ("download", "check"):
        for ticker, frame in frames.items():
            print(f"{ticker}: {frame.index[0].date()} to {frame.index[-1].date()}")
        return 1 if problems else 0
    if problems and not args.accept_data_problems:
        print("Backtest not run because of the data problems above.", file=sys.stderr)
        return 1

    args.results.mkdir(parents=True, exist_ok=True)
    log = args.results / "trials.csv"
    trials = pd.read_csv(log) if log.exists() else None
    prices = data.adjusted_closes(frames)
    if args.command == "combine":
        result = combine.evaluate_combined(prices, earlier_trials=trials)
        result.trials.to_csv(log, index=False)
        text = report(combine.TITLE, "Rule left out", result, data.fingerprint(tickers, args.data))
        (args.results / f"{combine.NAME}.md").write_text(text)
        print(text)
        return 0
    # Count every version in the batch first, so the order of the rules makes no difference.
    for rule in rules:
        trials = merge_trials(trials, try_versions(prices, rule))
    trials.to_csv(log, index=False)
    for rule in rules:
        result = evaluate(prices, rule, earlier_trials=trials)
        text = report(
            rule.title, rule.setting_name, result, data.fingerprint(rule.tickers, args.data)
        )
        (args.results / f"{rule.name}.md").write_text(text)
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
