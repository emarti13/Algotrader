"""Command line: download prices, check them, run the backtest."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

from . import data
from .config import TICKERS
from .evaluate import Evaluation, evaluate
from .strategy import RULES, Rule


def report(rule: Rule, result: Evaluation, fingerprint: str) -> str:
    lines = [
        f"# {rule.title}: {'PASS' if result.passed else 'FAIL'}",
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
    lines += ["", "| Months looked back | Sharpe |", "| --- | --- |"]
    lines += [f"| {months} | {value:.2f} |" for months, value in result.nearby.items()]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="algotrader")
    parser.add_argument("command", choices=["download", "check", "backtest"])
    parser.add_argument("--rule", choices=list(RULES), default="strongest")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--results", type=Path, default=Path("results"))
    parser.add_argument(
        "--accept-data-problems",
        action="store_true",
        help="run the backtest although the data checks found problems, once you have reviewed them",
    )
    args = parser.parse_args(argv)
    try:
        if args.command == "download":
            data.download(TICKERS, args.data)
        frames = data.load(TICKERS, args.data)
    except data.DataError as error:
        print(error, file=sys.stderr)
        return 2

    problems = data.find_problems(frames)
    for problem in problems:
        print("Data problem:", problem, file=sys.stderr)
    if args.command != "backtest":
        for ticker, frame in frames.items():
            print(f"{ticker}: {frame.index[0].date()} to {frame.index[-1].date()}")
        return 1 if problems else 0
    if problems and not args.accept_data_problems:
        print("Backtest not run because of the data problems above.", file=sys.stderr)
        return 1

    args.results.mkdir(parents=True, exist_ok=True)
    log = args.results / "trials.csv"
    earlier = pd.read_csv(log) if log.exists() else None
    rule = RULES[args.rule]
    result = evaluate(data.adjusted_closes(frames), rule, earlier_trials=earlier)
    result.trials.to_csv(log, index=False)
    text = report(rule, result, data.fingerprint(TICKERS, args.data))
    (args.results / f"{rule.name}.md").write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
