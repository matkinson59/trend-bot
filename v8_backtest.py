"""
v8_backtest.py: the one test of version 8 (trial 19).

The rules were registered in SPEC.md ("Version 8", Dec 1, 2026) and committed
before this file was written. In short: take bot 2's B5 mix (a third each of
version 2, trend-timed S&P 500 and sector momentum), scale it toward version 2's
10% volatility target with the 126-day covariance, never above 100% invested,
and trade weekly with the usual 2-point drift rule and 5 bp costs.

Usage:  python v8_backtest.py
Writes results/v8/ and adds trial 19 to trials.csv.
"""
import os
from datetime import date

import numpy as np
import pandas as pd

import backtest as bt
import bot2_backtest as b2
import strategy as s

TRIAL_ID = 19
B1_SHARPE, B1_MAX_DD = 0.38, -0.268       # registered bars, from results/v1/summary.md
OUT = os.path.join(bt.RESULTS_DIR, "v8")
PERIODS = (("2007", "2012"), ("2013", "2019"), ("2020", "2026"))


def v8_targets(mix_rows, closes, target_vol=s.TARGET_VOL, window=s.VOL_WINDOW):
    """Rule 2: k_t x m_t with k_t = min(10% / sigma_t, 1 / total of m_t).

    mix_rows are close rows (the row the mix holds from the next open). sigma_t
    comes from the 126-day covariance of daily close-to-close returns, times 252,
    as in strategy.target_weights_v2. Returns (targets, k)."""
    cols = list(mix_rows.columns)
    px = closes[cols]
    n = len(cols)
    cov = (px.pct_change().rolling(window).cov().values.reshape(len(px), n, n)
           * s.TRADING_DAYS)[px.index.get_indexer(mix_rows.index)]
    m = mix_rows.values
    var = np.einsum("ti,tij,tj->t", m, cov, m)
    total = m.sum(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        k = np.minimum(target_vol / np.sqrt(var), 1.0 / total)
        w = m * k[:, None]
    empty = total <= 0
    w[empty] = 0.0
    k[empty] = 0.0
    valid = ~np.isnan(m).any(axis=1) & np.isfinite(w).all(axis=1)
    return (pd.DataFrame(w, index=mix_rows.index, columns=cols)[valid],
            pd.Series(k, index=mix_rows.index)[valid])


def load():
    """Rule 1 and 4: the data and the B5 mix exactly as bot2_backtest.run_bases builds them."""
    tickers = list(dict.fromkeys(s.TICKERS + b2.SECTORS))
    opens, closes = s.load_bars(end=b2.END, tickers=tickers, require=s.TICKERS + b2.SECTORS_CORE)
    tbill = s.load_tbill(closes.index, end=b2.END)
    weekly = bt.first_day_of_week(closes.index)
    monthly = bt.first_day_of_month(closes.index)
    c9 = closes[s.TICKERS]
    b0_rows, b0_scores = s.target_weights_v2(c9, tbill), s.trend_scores(c9, tbill)
    b2_rows, _ = b2.b2_targets(closes)
    b3_rows, _ = b2.b3_targets(closes, tbill)
    b5_w = b2.b5_used([(b0_rows, weekly), (b2_rows, weekly), (b3_rows, monthly)], closes.index)
    cols = list(b5_w.columns)
    return {"opens": opens, "closes": closes, "tbill": tbill, "weekly": weekly,
            "b0": (b0_rows, b0_scores), "mix_rows": b2.as_close_rows(b5_w),
            "oA": opens[cols].bfill(), "cA": closes[cols].bfill()}


def sub_period(daily, tbill, lo, hi):
    part = daily.loc[lo:hi]
    m = bt.metrics(part, tbill)
    return m["annual_return"], m["sharpe"], m["max_drawdown"]


def main():
    d = load()
    tbill, weekly = d["tbill"], d["weekly"]
    targets, k = v8_targets(d["mix_rows"], d["cA"])
    v8_daily, v8_trades, _ = bt.simulate(targets, None, d["oA"], d["cA"], tbill, weekly, b2.START)
    mix_daily = bt.simulate(d["mix_rows"], None, d["oA"], d["cA"], tbill, weekly, b2.START)[0]
    o9, c9 = d["opens"][s.TICKERS], d["closes"][s.TICKERS]
    v2_daily = bt.simulate(*d["b0"], o9, c9, tbill, weekly, b2.START)[0]

    m8, m2, mmix = (bt.metrics(x, tbill) for x in (v8_daily, v2_daily, mix_daily))

    trials = pd.read_csv("trials.csv")
    trials = trials[trials["trial_id"] != TRIAL_ID]
    own_daily = m8["excess_daily"].mean() / m8["excess_daily"].std()
    trial_daily = list(trials["sharpe_excess"] / np.sqrt(s.TRADING_DAYS)) + [own_daily]
    dsr, sr0 = bt.deflated_sharpe(m8["excess_daily"], trial_daily)
    dsr_v2, _ = bt.deflated_sharpe(m2["excess_daily"], trial_daily)

    checks = [
        ("Annual return beats version 2's", m8["annual_return"] > m2["annual_return"],
         f"{bt.pct(m8['annual_return'])} vs {bt.pct(m2['annual_return'])}"),
        ("Sharpe ratio beats B1's 0.38", m8["sharpe"] > B1_SHARPE, f"{m8['sharpe']:.2f}"),
        ("Worst drawdown smaller than B1's -26.8%", m8["max_drawdown"] > B1_MAX_DD,
         bt.pct(m8["max_drawdown"])),
        ("Deflated Sharpe ratio at least 0.95 (19 trials)", dsr >= 0.95, f"{dsr:.3f}"),
    ]
    passed = all(ok for _, ok, _ in checks)

    # What it held, for the record (descriptive, decided nothing).
    idx = v8_daily.index
    held = targets.reindex(idx, method="ffill")
    spy = held.get("SPY", pd.Series(0.0, index=idx))
    k_live = k.reindex(idx, method="ffill")
    full = (held.sum(axis=1) >= 0.995)

    os.makedirs(OUT, exist_ok=True)
    v8_daily.to_csv(os.path.join(OUT, "equity.csv"))
    v8_trades.to_csv(os.path.join(OUT, "trades.csv"), index=False)

    lines = [f"# Version 8 results (trial {TRIAL_ID}, run {date.today():%b %d, %Y})\n",
             "Rules registered in `SPEC.md` (\"Version 8\") and committed before this test. "
             f"Period: {b2.START} to Nov 20, 2026. 5 bp costs, T-bill interest on cash, $100,000 start.\n",
             f"**Verdict: {'PASS' if passed else 'FAIL'}.**\n",
             "| Check | Result | Met |", "| --- | --- | --- |"]
    lines += [f"| {name} | {val} | {'yes' if ok else 'no'} |" for name, ok, val in checks]
    lines += ["", "| Portfolio | Annual return | Volatility | Sharpe | Max drawdown | Worst year | Turnover | Invested |",
              "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for name, m in (("Version 8", m8), ("Version 2", m2), ("Mix with no scaling (B5 base)", mmix)):
        lines.append(f"| {name} | {bt.pct(m['annual_return'])} | {bt.pct(m['annual_vol'])} | {m['sharpe']:.2f} | "
                     f"{bt.pct(m['max_drawdown'])} | {bt.pct(m['worst_year'])} ({m['worst_year_label']}) | "
                     f"{bt.pct(m['turnover'], 0)} | {bt.pct(m['invested'], 0)} |")
    lines += ["", f"Deflated Sharpe ratio counting all 19 trials: version 8 {dsr:.3f}, version 2 {dsr_v2:.3f}. "
              f"The best of 19 unskilled trials would be expected to reach a Sharpe ratio of about "
              f"{sr0:.2f} by luck.\n",
              "## Sub-periods\n", "| Period | Version 8 | Version 2 |", "| --- | --- | --- |"]
    for lo, hi in PERIODS:
        a8, a2 = sub_period(v8_daily, tbill, lo, hi), sub_period(v2_daily, tbill, lo, hi)
        lines.append(f"| {lo}-{hi} | {bt.pct(a8[0])}, Sharpe {a8[1]:.2f}, worst drop {bt.pct(a8[2])} | "
                     f"{bt.pct(a2[0])}, Sharpe {a2[1]:.2f}, worst drop {bt.pct(a2[2])} |")
    lines += ["", "## What it held (descriptive)\n",
              f"- Scale factor k: average {k_live.mean():.2f}, middle {k_live.median():.2f}; "
              f"100% invested on {bt.pct(full.mean(), 0)} of days.",
              f"- SPY weight: average {bt.pct(spy.mean())}, highest {bt.pct(spy.max())}, "
              f"above 40% on {bt.pct((spy > 0.40).mean(), 0)} of days.",
              ""]
    with open(os.path.join(OUT, "summary.md"), "w") as fh:
        fh.write("\n".join(lines))

    row = {"trial_id": TRIAL_ID, "date_run": str(date.today()), "spec_version": "8",
           "description": "Version 8: bot 2's B5 mix scaled to a 10% volatility target, at most 100% invested",
           "settings": "B5 mix; k = min(10%/vol, 1/total); 126-day covariance; weekly, 2-point drift; no borrowing",
           "sharpe_excess": round(m8["sharpe"], 3), "max_drawdown": round(m8["max_drawdown"], 4),
           "notes": "registered in SPEC.md before testing; chosen after the improvement sweep"}
    pd.concat([trials, pd.DataFrame([row])]).sort_values("trial_id").to_csv("trials.csv", index=False)
    print("\n".join(lines))
    return passed


if __name__ == "__main__":
    main()
