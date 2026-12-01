# Trend Bot

A paper-trading bot that follows price trends across nine ETFs. It holds an ETF only while that ETF's trend beats the return on Treasury bills, sizes positions against a 10% yearly volatility limit, and never shorts or borrows. Orders go to an Alpaca paper account, which uses simulated money and real market prices.

Built by Miles Atkinson. The rules were written down in a spec before any backtest results existed, and every backtest run gets a row in `trials.csv`, so the results can be checked for overfitting.

## Status

| Dates | Work | State |
| --- | --- | --- |
| Nov 23 to 29, 2026 | Trading rules and data loader | Done |
| Nov 30 to Dec 6 | Backtest, benchmarks and validation | Done (versions 1 and 2 passed; 3 and 4 failed) |
| Nov 23 | Rules locked at version 2 | Done |
| Nov 23 | Live bot built and tested on a simulated account | Done |
| Nov 23 | Versions 5 and 6 tested against version 2 | Done (version 2 stays; versions 1 and 6 run as shadows) |
| Nov 23 | Order check on the paper account | Done (limit orders accepted) |
| Nov 23 | Bot 2 (returns first, 25% drawdown cap): five candidates registered and tested | Done (none passed; bot 2 not launched) |
| Nov 23 | Bot 2, round 2 (30% ceiling): two candidates registered and tested | Done (version 7 came closest but did not pass; it runs as a shadow, and bot 2 is not launched) |
| Nov 23 to 27 | Live bot in dry-run mode | In progress |
| Nov 30 | Live paper trading starts (version 2; versions 1, 6 and 7 as shadows) | Not started |

## Backtest

Six versions were written into the spec before each was tested, from February 2007 to November 2026, starting with $100,000 and paying a 5 basis point cost on every trade. Version 1 treats 10% volatility as a ceiling, version 2 as a target, version 3 adds four ETFs to version 2, version 4 is version 3 at 1.5 times the size through 2x funds, version 5 is version 2 with weak trend scores kept as small positions instead of being scaled back up, and version 6 is version 5 at a 15% volatility target. Version 7 comes from bot 2's second round (below): an equal mix of version 2, trend-timed S&P 500 and sector momentum at 1.7 times the size, with exposure cut from a 15% to a 30% drawdown.

| Portfolio | Ending value | Annual return | Volatility | Sharpe | Max drawdown | Passed its bars |
| --- | --- | --- | --- | --- | --- | --- |
| Version 1 | $207,997 | 3.8% | 5.1% | 0.46 | -7.2% | Yes |
| Version 2 | $259,331 | 5.0% | 8.1% | 0.45 | -15.5% | Yes |
| Version 3 | $215,498 | 4.0% | 7.7% | 0.35 | -15.2% | No |
| Version 4 | $231,481 | 4.4% | 10.8% | 0.31 | -20.9% | No |
| Version 5 | $217,931 | 4.1% | 5.9% | 0.44 | -9.5% | No |
| Version 6 | $249,097 | 4.8% | 7.4% | 0.46 | -11.3% | No |
| Version 7 (bot 2 round 2, 1.7x) | $384,354 | 7.1% | 13.8% | 0.45 | -26.3% | No |
| Version 8 (bot 2's mix, scaled to 10%, no borrowing) | $369,817 | 6.8% | 10.1% | 0.55 | -21.1% | Yes, deflated Sharpe 0.952 |
| 60% SPY / 40% IEF | $440,824 | 7.8% | 11.0% | 0.60 | -32.5% | |
| SPY | $686,598 | 10.3% | 19.6% | 0.52 | -55.2% | |

Versions 3 to 6 failed the deflated Sharpe ratio bar (0.875, 0.810, 0.927 and 0.939 against 0.95). Counting the eleven trials of versions 1 to 6, versions 1 and 2 also fall just below it (0.939 and 0.934); counting all 18 trials, including bot 2's, version 2's is 0.899. Version 5 cut the worst drop to -9.5% but earned less and had a slightly lower Sharpe ratio than version 2. Version 6 had a slightly higher Sharpe ratio (0.459 against 0.449) and a smaller worst drop (-11.3% against -15.5%), but its 15% target was chosen after seeing version 5, so it runs as a shadow rather than replacing version 2. During the live run, the log also tracks versions 1, 2, 6, 7 and 8 as simulated shadows from the go-live date. No version earned as much as SPY or a 60/40 portfolio. Run through the live bot's own order code with the cheaper funds, BOXX, the cash buffer and the 1% price limits, version 2 still returns 5.0% a year with a 0.452 Sharpe ratio and a -15.7% worst drop ([details](results/v2_live/summary.md)). Version 2 is locked for the live paper run and is the only version the bot runs; the live plan (cheaper equivalent funds, idle cash in a T-bill fund) is in [SPEC.md](SPEC.md#locked-version-2).

### Bot 2: returns first, with a 25% drawdown cap

A second bot was planned to aim for the highest return with no more than about a 25% drop, using leverage up to 2x, a floor rule that cuts exposure as the account nears 75% of its peak, and leverage chosen by bootstrap. Five candidates were registered in [SPEC.md](SPEC.md#bot-2-registered-candidates-nov-23-2026) before testing (trials 12 to 16). None passed: the best, an equal mix of version 2, trend-timed S&P 500 and sector momentum, had a deflated Sharpe ratio of 0.785. The fallback, version 2 at 1.5x, earned 4.2% a year against 4.9% for version 2 with no leverage. The mix itself raised the Sharpe ratio to 0.53 without leverage, but the floor rule cost 1.3 to 3.3 points a year, and without it leverage broke the cap in about half or more of simulated ten-year paths ([results](results/bot2/summary.md), [diagnostics](results/bot2/diagnostics.md)). A second round with a firm 30% ceiling tested the same mix with two floor rules (trials 17 and 18). The better one, now called version 7 (registered as B7), leaves exposure alone until a 15% drawdown and cuts it to zero by 30%. It returned 7.1% a year with a -26.3% worst drop and a 0.45 Sharpe ratio, but its deflated Sharpe ratio was 0.901, against 0.95, about the same as version 2's 0.899 counting all 18 trials ([round 2 results](results/bot2_round2/summary.md)). Yahoo's prices were cross-checked against Alpha Vantage: total returns for SPY and XLK since January 2007 match within 0.06%.

### Version 8: the mix without borrowing

After an improvement sweep of version 2 (fees, costs, signals, sizing, new sources of return; [evidence](results/v8_evidence.md)), version 8 was registered on Dec 1, 2026 as trial 19: bot 2's mix with no leverage, scaled toward version 2's own 10% volatility target and never above 100% invested. It passed all four checks: 6.8% a year against version 2's 5.0%, a 0.55 Sharpe ratio, a -21.1% worst drop, and a deflated Sharpe ratio of 0.952 against the 0.95 bar. The gain came mostly from 2013 to 2019, when US stocks led (9.0% a year against 3.7%); from 2007 to 2012 it trailed version 2. It was designed after seeing the mix's result, so it runs as a shadow, and version 2 stays the trading version until the Mar 12, 2027 review ([results](results/v8/summary.md)).

Full results: [comparison of all versions](results/comparison.md), [version 1](results/v1/summary.md), [version 2](results/v2/summary.md), [version 3](results/v3/summary.md), [version 4](results/v4/summary.md), [version 5](results/v5/summary.md), [version 6](results/v6/summary.md).

![Growth of $100,000](results/comparison.png)

## The rules

1. The bot trades nine ETFs: SPY, EFA, EEM, VNQ, IEF, TLT, TIP, GLD and DBC. Together they cover US and foreign stocks, real estate, Treasuries, gold and commodities.
2. For lookbacks of 21, 63, 126 and 252 trading days, it checks whether each ETF's total return beat T-bills over the same window. The trend score is the share of the four checks that pass: 0, 0.25, 0.5, 0.75 or 1.
3. Each ETF starts at 1/9 of the portfolio. If the equal-weight mix has run above 10% yearly volatility over the last 126 days, all nine shrink by the same factor. Each weight is then multiplied by its trend score, and the rest stays in cash. Version 2 instead scales the weights up or down to 10% expected volatility, with at most 25% in any ETF and at most 100% invested. Version 3 uses the version 2 sizing on 13 ETFs; each new ETF joins once it has a year of prices.
4. It trades once a week. An ETF trades when its trend score has changed since its last trade, or when its weight has drifted more than 2 percentage points from target.

The full rules are in [SPEC.md](SPEC.md).

## Files

| File | What it does |
| --- | --- |
| `SPEC.md` | The strategy spec, committed before any backtest results |
| `strategy.py` | The trading rules, shared by the backtest and the live bot |
| `bot.py` | The live bot: one run per weekday, trades on the week's first trading day, logs every day (`python bot.py --simulate` runs it against a pretend $100,000 account) |
| `broker.py` | Talks to Alpaca's paper API and refuses any other address; also holds the pretend account the tests use |
| `setup/trend-bot.yml` | The GitHub Actions schedule, to be copied to `.github/workflows/` |
| `setup/order-check.yml` | A one-time, run-by-hand check that the paper account accepts the bot's limit orders |
| `bot2_round2.py` | Bot 2's round 2 (30% ceiling): B6 and version 7, after `bot2_backtest.py` (writes `results/bot2_round2/`) |
| `v8_backtest.py` | The one registered test of version 8, trial 19 (writes `results/v8/`) |
| `bot2_backtest.py` | Bot 2's registered candidates, leverage by bootstrap and the winner rule (`python bot2_backtest.py`, writes `results/bot2/`); `tools/bot2_diagnostics.py` explains the results |
| `backtest.py` | Runs a spec version with its benchmarks and variants over 2007 to 2026 (`python backtest.py 2`) and writes `results/v1/` to `results/v6/` |
| `results/` | Summary, daily equity, every trade, every position from entry to exit, and the chart |
| `tests/` | Fail if any rule uses future prices, if the portfolio shorts or borrows, if the backtest's dollars don't reconcile, if version 3 holds an ETF before it has a year of prices, or if the live bot ever borrows, trades twice in a week, or trades on stale data |
| `tools/as_live_backtest.py` | Backtests version 2 through the live bot's own order code, adding the cheaper funds, BOXX, the cash buffer and the price limits one at a time; writes `results/v2_live/` |
| `tools/v2_diagnostics.py` | Describes where version 2's return, limits and trading came from (writes `results/v2_diagnostics.md`); changes no rule |
| `tools/v8_evidence.py` | Describes bot 2's mix with no leverage against version 2 (correlations, sub-periods, deflated Sharpe, holdings) for the improvement sweep (writes `results/v8_evidence.md`); not a trial |
| `tools/two_x_costs.py` | Measures what each 2x fund costs per year beyond twice its 1x ETF (used by version 4) |
| `trials.csv` | One row per backtest run, used for the deflated Sharpe ratio |

## Data

Prices come from Yahoo Finance through the `yfinance` library, adjusted for splits and dividends. The T-bill yield is Yahoo's `^IRX` series. If Yahoo fails, the live bot uses Alpaca's daily bars and FRED's 3-month T-bill rate instead. Trades go through Alpaca's paper trading API.

Paper trading only. Nothing here is investment advice.
