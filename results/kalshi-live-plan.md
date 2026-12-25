# Live Kalshi recording: the rule and pass marks

Written on December 25, 2026, before any live data was recorded. The pass marks must not be loosened
afterwards. No real money and no orders are involved.

## Question

On Polymarket, a group of accounts keeps earning about 0.5 cents per contract by leaving offers that
rarely get filled just after Bitcoin moves against them. Would the same habit pay on Kalshi's
15-minute Bitcoin contracts at a speed a small trader can buy? Past trades could not answer it,
because they do not show how long the line is at each price or which orders were pulled in time.

## Data

- Four weeks of every order book change, trade and settlement index tick for `KXBTC15M`.
- Binance futures trades for the same weeks, from its public archive, downloaded afterwards.
- Weeks 1 and 2 choose the settings. Weeks 3 and 4 judge them, once.

## Rule

- Rest one order for 10 contracts at the best bid for yes and one at the best bid for no, from the
  opening until 60 seconds before the close. Hold what is filled to the result.
- Each order joins the back of the line. It is filled only after trades at its price have used up
  everything that was ahead of it. Cancellations ahead of it are not counted, so fills are
  understated rather than overstated.
- Pull an order when Binance futures have moved against it by at least X over the last second. Put it
  back once that is no longer true. Move an order when the best bid moves.
- Every reaction arrives late: 70 milliseconds after the Binance trade, and 10 milliseconds after a
  Kalshi change. An order that trades in the meantime counts as filled.
- Never hold more than 50 contracts net on one side of a contract. Stop resting on that side instead.
- Settings to choose from in weeks 1 and 2: X of 0.25, 0.5, 1 or 2 hundredths of a percent, and best
  bids between 10 and 90 cents, or 30 and 70 cents. That is eight versions.

## Pass marks, all on weeks 3 and 4

1. Average profit of at least 0.2 cents per contract, valued 60 seconds after each fill.
2. That average is at least 3 standard errors above zero, with contracts as the unit.
3. Profit held to the result is above zero in both weeks.
4. At least 300 contracts (the 15-minute markets, not shares) with a fill.
5. Marks 1 and 3 still hold when reactions take 250 milliseconds instead of 70.

Valuing after 60 seconds is the main measure because results held to the end are so noisy that two
weeks could not separate 0.5 cents from luck. Mark 3 guards against prices that drift back later.

A pass would justify a paper test, not real money. A fail ends this idea on Kalshi.

## When the recording is not good enough

The test waits, or uses fewer days, if more than 5% of the minutes are missing. Fifteen-minute
contracts with any gap in the order book are left out.
