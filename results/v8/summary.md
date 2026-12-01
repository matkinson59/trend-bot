# Version 8 results (trial 19, run Dec 01, 2026)

Rules registered in `SPEC.md` ("Version 8") and committed before this test. Period: 2007-02-12 to Nov 20, 2026. 5 bp costs, T-bill interest on cash, $100,000 start.

**Verdict: PASS.**

| Check | Result | Met |
| --- | --- | --- |
| Annual return beats version 2's | 6.8% vs 5.0% | yes |
| Sharpe ratio beats B1's 0.38 | 0.55 | yes |
| Worst drawdown smaller than B1's -26.8% | -21.1% | yes |
| Deflated Sharpe ratio at least 0.95 (19 trials) | 0.952 | yes |

| Portfolio | Annual return | Volatility | Sharpe | Max drawdown | Worst year | Turnover | Invested |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Version 8 | 6.8% | 10.1% | 0.55 | -21.1% | -6.8% (2022) | 557% | 84% |
| Version 2 | 5.0% | 8.1% | 0.45 | -15.5% | -8.8% (2022) | 925% | 89% |
| Mix with no scaling (B5 base) | 5.8% | 8.4% | 0.54 | -17.1% | -6.6% (2018) | 364% | 71% |

Deflated Sharpe ratio counting all 19 trials: version 8 0.952, version 2 0.889. The best of 19 unskilled trials would be expected to reach a Sharpe ratio of about 0.17 by luck.

## Sub-periods

| Period | Version 8 | Version 2 |
| --- | --- | --- |
| 2007-2012 | 4.7%, Sharpe 0.41, worst drop -21.1% | 5.8%, Sharpe 0.60, worst drop -15.4% |
| 2013-2019 | 9.0%, Sharpe 0.90, worst drop -14.1% | 3.7%, Sharpe 0.44, worst drop -10.2% |
| 2020-2026 | 6.2%, Sharpe 0.35, worst drop -20.5% | 5.4%, Sharpe 0.31, worst drop -15.5% |

## What it held (descriptive)

- Scale factor k: average 1.30, middle 1.11; 100% invested on 36% of days.
- SPY weight: average 26.0%, highest 46.0%, above 40% on 7% of days.
