"""Checks for the live bot, run against SimBroker with made-up prices.
Nothing here touches the network or Alpaca.

Run from the repo folder with:  python -m pytest tests
"""
import json
import os
import sys
from datetime import date

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bot  # noqa: E402
import strategy as s  # noqa: E402
from broker import AlpacaBroker, SimBroker  # noqa: E402

NY = "America/New_York"
FUND_PRICES = {f: 100.0 for f in bot.MANAGED}


def make_data(end="2026-12-11", n=700, seed=1):
    days = pd.bdate_range(end=end, periods=n)
    rng = np.random.default_rng(seed)
    drift = np.linspace(-0.0004, 0.0006, len(s.TICKERS))
    rets = rng.normal(drift, 0.01, size=(n, len(s.TICKERS)))
    closes = pd.DataFrame(100 * np.cumprod(1 + rets, axis=0), index=days, columns=s.TICKERS)
    tbill = pd.Series(0.04, index=days)
    return closes, tbill, "yahoo"


def trading_days(data, extra=()):
    return sorted({d.date() for d in data[0].index} | set(extra))


def at(day, hour=10, minute=17):
    return pd.Timestamp(f"{day} {hour}:{minute}", tz=NY)


def go(broker, tmp_path, day, data, enabled=True, dividend_fn=None):
    return bot.run(broker, enabled, log_dir=tmp_path, now=at(day), data=data,
                   dividend_fn=dividend_fn or (lambda sym: pd.Series(dtype=float)),
                   opens_fn=lambda syms: {}, timeout=0,
                   shadow_fn=lambda since, today, tbill: ({"v1": 1.0, "v2": 2.0, "v6": 6.0}, None))


def test_dry_run_sends_nothing(tmp_path):
    data = make_data()
    broker = SimBroker(100_000, FUND_PRICES, trading_days(data, [date(2026, 12, 14)]))
    row = go(broker, tmp_path, "2026-12-14", data, enabled=False)
    assert broker.sent == []
    assert row["status"].startswith("dry run")
    state = json.loads((tmp_path / "state.json").read_text())
    assert state["evaluated_week"] == "2026W51" and state["last_scores"] == {}
    plan = pd.read_csv(tmp_path / "orders.csv")
    assert (plan["phase"] == "plan").all() and plan["dry_run"].all()


def test_first_live_run_buys_targets_and_never_borrows(tmp_path):
    data = make_data()
    broker = SimBroker(100_000, FUND_PRICES, trading_days(data, [date(2026, 12, 14)]))
    row = go(broker, tmp_path, "2026-12-14", data)
    assert row["status"].startswith("traded")
    assert broker.cash >= 0
    equity = broker.account()["equity"]
    assert broker.cash <= bot.CASH_BUFFER * equity + bot.MIN_BOXX_ORDER   # smaller leftovers stay as cash
    targets = s.target_weights_v2(data[0], data[1]).iloc[-1]
    for t in s.TICKERS:
        # buys are sized at their limit price (1% above), so each lands up to 1% of its target short
        assert targets[t] * (1 - bot.LIMIT_BAND) - 0.006 <= row[f"actual_{t}"] <= targets[t] + 0.001
    left = max(0.0, 1 - targets.sum() - bot.CASH_BUFFER)
    assert left - 0.002 <= row["boxx_weight"] <= left + bot.LIMIT_BAND * targets.sum() + 0.002
    assert all(o["type"] == "limit" for o in broker.sent)
    sides = [o["side"] for o in broker.sent]
    assert "sell" not in sides                      # nothing to sell on day one


def test_only_one_trading_run_per_week(tmp_path):
    data = make_data()
    broker = SimBroker(100_000, FUND_PRICES, trading_days(data, [date(2026, 12, 14), date(2026, 12, 15)]))
    go(broker, tmp_path, "2026-12-14", data)
    n = len(broker.sent)
    data2 = (pd.concat([data[0], data[0].iloc[[-1]].set_axis([pd.Timestamp("2026-12-14")])]),
             pd.concat([data[1], pd.Series([0.04], index=[pd.Timestamp("2026-12-14")])]), "yahoo")
    row = go(broker, tmp_path, "2026-12-15", data2)
    assert len(broker.sent) == n and row["status"] == "no-trade day"


def test_sells_first_and_buys_scale_to_real_cash():
    broker = SimBroker(500, FUND_PRICES, [date(2026, 12, 14)], partial_fill={"VOO": 0.5})
    broker.qty = {"VOO": 300.0}                     # $30,000 of the SPY slot
    equity = broker.account()["equity"]
    positions = broker.positions()
    targets = pd.Series(0.0, index=s.TICKERS)
    targets["SPY"], targets["IEF"] = 0.10, 0.25
    dollars = {"SPY": -20_000.0, "IEF": 25_000.0}
    sent, notes = bot.execute(broker, dollars, targets, positions, equity, "2026W51", timeout=0)
    sides = [o["side"] for o in broker.sent]
    assert sides.index("sell") < sides.index("buy")
    assert broker.cash >= 0
    assert any("scaled" in n for n in notes) and any("not fully filled" in n for n in notes)
    assert broker.qty["IEF"] * 100 < 25_000         # only bought what the cash allowed


def test_stale_data_blocks_and_retries_next_day(tmp_path):
    data = make_data(end="2026-12-09")
    broker = SimBroker(100_000, FUND_PRICES, trading_days(data, [date(2026, 12, 10), date(2026, 12, 11),
                                                                 date(2026, 12, 14)]))
    row = go(broker, tmp_path, "2026-12-14", data)
    assert row["status"].startswith("blocked") and "price data ends" in row["status"]
    assert broker.sent == []
    assert json.loads((tmp_path / "state.json").read_text()).get("evaluated_week") is None


def test_holiday_skip(tmp_path):
    data = make_data()
    broker = SimBroker(100_000, FUND_PRICES, trading_days(data), is_open=False)
    row = go(broker, tmp_path, "2026-12-25", data)
    assert row["status"] == "holiday skip" and broker.sent == []


def test_orders_already_sent_this_week_block(tmp_path):
    data = make_data()
    earlier = {"id": "x", "client_order_id": "tb-2026W51-VOO-buy", "symbol": "VOO", "side": "buy",
               "status": "filled", "submitted_at": at("2026-12-14", 10, 20).isoformat()}
    broker = SimBroker(100_000, FUND_PRICES, trading_days(data, [date(2026, 12, 14)]), past_orders=[earlier])
    row = go(broker, tmp_path, "2026-12-14", data)
    assert "already sent this week" in row["status"] and broker.sent == []


def test_catch_up_when_the_first_day_of_the_week_was_missed(tmp_path):
    data = make_data(end="2026-12-14")
    broker = SimBroker(100_000, FUND_PRICES, trading_days(data, [date(2026, 12, 15)]))
    row = go(broker, tmp_path, "2026-12-15", data)
    assert row["status"].startswith("traded") and "catch-up" in row["flags"]


def test_rerun_same_day_keeps_one_row_and_counts_income_once(tmp_path):
    data = make_data()
    days = trading_days(data, [date(2026, 12, 14), date(2026, 12, 15)])
    broker = SimBroker(100_000, FUND_PRICES, days)
    go(broker, tmp_path, "2026-12-14", data)
    data2 = (pd.concat([data[0], data[0].iloc[[-1]].set_axis([pd.Timestamp("2026-12-14")])]),
             pd.concat([data[1], pd.Series([0.04], index=[pd.Timestamp("2026-12-14")])]), "yahoo")
    div = lambda sym: pd.Series({date(2026, 12, 15): 0.30}) if sym == "IEF" else pd.Series(dtype=float)  # noqa: E731
    first = go(broker, tmp_path, "2026-12-15", data2, dividend_fn=div)
    second = go(broker, tmp_path, "2026-12-15", data2, dividend_fn=div)
    daily = pd.read_csv(tmp_path / "daily.csv")
    assert (daily["date"] == "2026-12-15").sum() == 1
    assert first["income_today"] > 0
    assert np.isclose(second["income_total"], first["income_total"])     # the second run returned the first row
    assert np.isclose(json.loads((tmp_path / "state.json").read_text())["income_total"], first["income_total"])


def test_whole_shares_when_a_fund_is_not_fractionable(tmp_path):
    data = make_data()
    broker = SimBroker(100_000, FUND_PRICES, trading_days(data, [date(2026, 12, 14)]),
                       not_fractionable={"VOO", s.CASH_ETF})
    go(broker, tmp_path, "2026-12-14", data)
    for o in broker.sent:
        if o["symbol"] in {"VOO", s.CASH_ETF}:
            assert float(o["filled_qty"]).is_integer()
    assert broker.cash >= 0


def test_safety_checks_catch_bad_targets_and_big_orders():
    acct = {"cash": 1000.0, "status": "ACTIVE", "trading_blocked": False, "account_blocked": False}
    targets = pd.Series(0.1, index=s.TICKERS)
    targets["SPY"] = 0.30
    p = bot.safety_problems(targets, {"SPY": 35_000.0}, 100_000, acct, True, None, None)
    assert any("above 25%" in x for x in p) and any("above 30% of equity" in x for x in p)
    assert any("add up to" in x for x in p)


def test_live_broker_only_accepts_the_paper_address():
    with pytest.raises(ValueError):
        AlpacaBroker("key", "secret", base_url="https://api.alpaca.markets")
    with pytest.raises(ValueError):
        AlpacaBroker(None, None)
    assert AlpacaBroker("key", "secret").base == "https://paper-api.alpaca.markets"


def test_boxx_holds_whatever_the_targets_leave(tmp_path):
    data = make_data(seed=8)                        # targets add up to about 80%
    broker = SimBroker(100_000, FUND_PRICES, trading_days(data, [date(2026, 12, 14)]))
    row = go(broker, tmp_path, "2026-12-14", data)
    targets = s.target_weights_v2(data[0], data[1]).iloc[-1]
    assert targets.sum() < 0.9
    left = 1 - targets.sum() - bot.CASH_BUFFER
    assert left - 0.002 <= row["boxx_weight"] <= left + bot.LIMIT_BAND * targets.sum() + 0.002
    # BOXX is sized at its limit too, so up to 1% of the BOXX buy stays as cash
    slack = bot.MIN_BOXX_ORDER + bot.LIMIT_BAND * row["boxx_weight"] * row["equity_alpaca"] + 10
    assert abs(row["cash"] - bot.CASH_BUFFER * row["equity_alpaca"]) < slack


def test_next_week_rebalances_end_to_end(tmp_path):
    week1 = make_data(seed=8)
    week2 = make_data(end="2026-12-18", seed=5)     # different prices, so different scores
    days = trading_days(week1, [date(2026, 12, 14)]) + trading_days(week2, [date(2026, 12, 21)])
    broker = SimBroker(100_000, FUND_PRICES, sorted(set(days)))
    go(broker, tmp_path, "2026-12-14", week1)
    first = len(broker.sent)
    row = go(broker, tmp_path, "2026-12-21", week2)
    new = broker.sent[first:]
    assert row["status"].startswith("traded")
    sides = [o["side"] for o in new]
    assert "sell" in sides and sides.index("sell") < sides.index("buy")
    assert broker.cash >= 0
    targets = s.target_weights_v2(week2[0], week2[1]).iloc[-1]
    for t in s.TICKERS:
        assert abs(row[f"actual_{t}"] - targets[t]) < 0.006


def test_crash_is_written_to_the_log(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["bot.py"])
    monkeypatch.delenv("ALPACA_API_KEY_ID", raising=False)
    monkeypatch.delenv("ALPACA_API_SECRET_KEY", raising=False)
    with pytest.raises(ValueError):
        bot.main()
    daily = pd.read_csv(tmp_path / "log" / "daily.csv")
    assert daily["status"].iloc[-1].startswith("error: ValueError: Alpaca keys are missing")
    assert (tmp_path / "log" / "errors.csv").exists()


def test_crash_keeps_a_row_already_written_today(tmp_path):
    data = make_data()
    broker = SimBroker(100_000, FUND_PRICES, trading_days(data, [date(2026, 12, 14)]))
    go(broker, tmp_path, "2026-12-14", data)
    bot.record_crash(RuntimeError("boom"), True, log_dir=tmp_path, now=at("2026-12-14"))
    daily = pd.read_csv(tmp_path / "daily.csv")
    assert len(daily) == 1 and daily["status"].iloc[0].startswith("traded")
    assert "boom" in pd.read_csv(tmp_path / "errors.csv")["error"].iloc[0]


def test_live_record_starts_at_the_first_live_run(tmp_path):
    week1 = make_data(end="2026-12-04")
    week2 = make_data(end="2026-12-11")
    days = sorted(set(trading_days(week1, [date(2026, 12, 7)]) + trading_days(week2, [date(2026, 12, 14)])))
    broker = SimBroker(100_000, FUND_PRICES, days)
    dry = go(broker, tmp_path, "2026-12-07", week1, enabled=False)
    assert dry["status"].startswith("dry run") and not broker.sent
    live = go(broker, tmp_path, "2026-12-14", week2, enabled=True)
    state = json.load(open(tmp_path / "state.json"))
    assert live["status"].startswith("traded")
    assert state["live_since"] == state["start_date"] == "2026-12-14"
    assert live["income_total"] == 0                # no interest counted for the dry-run week
    assert abs(live["return_since_start"] + live["cost_total"] / 100_000) < 1e-9



def test_shadows_follow_the_backtest_from_go_live():
    data = make_data(end="2026-12-18")
    closes, tbill = data[0], data[1]
    bars = lambda start, today: (closes * 0.999, closes)          # opens a touch below closes
    out, close_day = bot.shadow_equity("2026-12-14", date(2026, 12, 21), tbill, bars_fn=bars,
                                       v7_bars_fn=make_v7_bars)
    assert close_day == date(2026, 12, 18) and set(out) == {"v1", "v2", "v6", "v7", "v8"}
    assert all(50_000 < v < 150_000 for v in out.values())
    from backtest import first_day_of_week, simulate
    weekly = first_day_of_week(closes.index)
    expect = simulate(s.target_weights_v2(closes, tbill), s.trend_scores(closes, tbill),
                      closes * 0.999, closes, tbill, weekly, pd.Timestamp("2026-12-14"))[0]["equity"].iloc[-1]
    assert abs(out["v2"] - expect) < 0.01
    before, none_yet = bot.shadow_equity("2026-12-21", date(2026, 12, 21), tbill, bars_fn=bars,
                                         v7_bars_fn=make_v7_bars)
    assert none_yet is None and set(before.values()) == {100_000.0} and "v7" in before and "v8" in before


def make_v7_bars(start=None, today=None, end="2026-12-18", n=900, seed=7):
    """Made-up prices for the nine ETFs and the eleven sector funds."""
    import bot2_backtest as b2
    tickers = list(dict.fromkeys(s.TICKERS + b2.SECTORS))
    days = pd.bdate_range(end=end, periods=n)
    rng = np.random.default_rng(seed)
    rets = rng.normal(0.0003, 0.01, size=(n, len(tickers)))
    closes = pd.DataFrame(100 * np.cumprod(1 + rets, axis=0), index=days, columns=tickers)
    return closes * 0.999, closes


def test_v7_shadow_runs_its_rules_from_go_live():
    closes9, tbill, _ = make_data(end="2026-12-18")
    bars = lambda start, today: (closes9 * 0.999, closes9)
    out, _ = bot.shadow_equity("2026-12-14", date(2026, 12, 21), tbill, bars_fn=bars, v7_bars_fn=make_v7_bars)
    o7, c7 = make_v7_bars()
    rates = pd.Series(0.04, index=c7.index)
    direct = bot.v7_equity(pd.Timestamp("2026-12-14"), o7, c7, rates)
    assert out["v7"] == direct and 50_000 < direct < 150_000 and direct != 100_000.0


def test_v7_failure_leaves_other_shadows_and_is_flagged(tmp_path):
    closes9, tbill, _ = make_data(end="2026-12-18")
    bars = lambda start, today: (closes9 * 0.999, closes9)

    def broken(start, today):
        raise ConnectionError("no sector data")

    out, close_day = bot.shadow_equity("2026-12-14", date(2026, 12, 21), tbill, bars_fn=bars, v7_bars_fn=broken)
    assert out["v7"] is None and out["v8"] is None and all(out[k] is not None for k in ("v1", "v2", "v6"))
    data = make_data()
    broker = SimBroker(100_000, FUND_PRICES, trading_days(data, [date(2026, 12, 14)]))
    row = bot.run(broker, True, log_dir=tmp_path, now=at("2026-12-14"), data=data,
                  dividend_fn=lambda sym: pd.Series(dtype=float), opens_fn=lambda syms: {}, timeout=0,
                  shadow_fn=lambda since, today, tbill: ({"v1": 1.0, "v2": 2.0, "v6": 6.0, "v7": None}, None))
    assert "shadow v7 not updated" in row["flags"]


def test_shadows_are_logged_only_once_live(tmp_path):
    data = make_data()
    broker = SimBroker(100_000, FUND_PRICES, trading_days(data, [date(2026, 12, 14)]))
    dry = go(broker, tmp_path, "2026-12-14", data, enabled=False)
    assert "shadow_v2" not in dry
    live = go(broker, tmp_path, "2026-12-14", data, enabled=True)
    assert live["shadow_v1"] == 1.0 and live["shadow_v6"] == 6.0



def test_every_order_has_a_price_limit_within_one_percent(tmp_path):
    data = make_data()
    broker = SimBroker(100_000, FUND_PRICES, trading_days(data, [date(2026, 12, 14)]))
    go(broker, tmp_path, "2026-12-14", data)
    assert broker.sent
    for o in broker.sent:
        ref = FUND_PRICES[o["symbol"]]
        assert o["type"] == "limit"
        if o["side"] == "buy":
            assert ref <= o["limit_price"] <= ref * 1.01 + 1e-9
            assert o["qty"] * o["limit_price"] <= 100_000          # sized at the limit price
        else:
            assert ref * 0.99 - 1e-9 <= o["limit_price"] <= ref
    assert bot.limit_for("buy", 635.547) == 641.90 and bot.limit_for("sell", 635.547) == 629.20


def test_glitch_price_is_refused_not_filled(tmp_path):
    data = make_data()
    days = trading_days(data, [date(2026, 12, 14)])
    broker = SimBroker(100_000, FUND_PRICES, days, fill_prices={"VOO": 130.0})  # VOO trades 30% too high
    row = go(broker, tmp_path, "2026-12-14", data)
    voo = [o for o in broker.sent if o["symbol"] == "VOO"]
    assert voo                                       # the SPY slot buys on this test day
    if voo:
        assert all(o["filled_qty"] == 0 for o in voo)
        assert "VOO" not in broker.qty or broker.qty["VOO"] == 0
        assert "not fully filled" in row["flags"]
    assert broker.cash >= 0


def test_glitch_on_a_sell_keeps_the_shares():
    broker = SimBroker(500, FUND_PRICES, [date(2026, 12, 14)], fill_prices={"VOO": 60.0})
    broker.qty = {"VOO": 300.0}
    targets = pd.Series(0.0, index=s.TICKERS)
    targets["IEF"] = 0.25
    sent, notes = bot.execute(broker, {"SPY": -30_000.0, "IEF": 25_000.0}, targets,
                              broker.positions(), broker.account()["equity"], "2026W51", timeout=0)
    assert broker.qty["VOO"] == 300.0                # not sold at a 40% loss
    assert broker.cash >= 0
    assert broker.qty.get("IEF", 0) * 100 <= 500     # buys used only the cash already there
    assert any("not fully filled" in n for n in notes)


def test_refused_limit_orders_fall_back_to_market(tmp_path):
    data = make_data()
    broker = SimBroker(100_000, FUND_PRICES, trading_days(data, [date(2026, 12, 14)]), reject_limit=True)
    row = go(broker, tmp_path, "2026-12-14", data)
    assert row["status"].startswith("traded") and broker.sent
    assert all(o["type"] == "market" and o["client_order_id"].endswith("-m") for o in broker.sent)
    assert "sent at market" in row["flags"] and broker.cash >= 0


def test_fills_up_to_the_limit_never_borrow(tmp_path):
    data = make_data()
    worse = {sym: p * 1.0099 for sym, p in FUND_PRICES.items()}               # every fill just inside the limit
    broker = SimBroker(100_000, FUND_PRICES, trading_days(data, [date(2026, 12, 14)]), fill_prices=worse)
    go(broker, tmp_path, "2026-12-14", data)
    assert broker.cash >= 0



def test_order_check_places_unfillable_orders_and_cancels_them(tmp_path):
    broker = SimBroker(100_000, FUND_PRICES, [date(2026, 11, 24)])
    out = bot.check_orders(broker, log_dir=tmp_path, now=at("2026-11-24", 11, 0), pause=0)
    assert [t["accepted"] for t in out["tests"]] == [True, True]
    assert all(t["status_after_cancel"] == "canceled" and t["filled_qty"] == 0 for t in out["tests"])
    assert not broker.qty and broker.cash == 100_000
    assert all(t["limit_price"] == 50.0 for t in out["tests"])
    assert (tmp_path / "order_check.json").exists() and set(out["prices"]) == set(bot.MANAGED)


def test_order_check_reports_a_refused_limit_order(tmp_path):
    broker = SimBroker(100_000, FUND_PRICES, [date(2026, 11, 24)], reject_limit=True)
    out = bot.check_orders(broker, log_dir=tmp_path, now=at("2026-11-24", 11, 0), pause=0)
    assert out["tests"][0]["accepted"] is False and "422" in out["tests"][0]["error"]


# --- Nov 30, 2026 go-live failure: a Yahoo glitch, then a refused Alpaca backup ---

def test_yahoo_is_retried_before_the_backup(monkeypatch):
    calls = {"n": 0}
    closes = make_data(end="2026-11-27", n=300)[0]

    def flaky(start, threads=True):
        calls["n"] += 1
        calls["threads"] = threads
        if calls["n"] == 1:
            raise ValueError("database is locked")
        return closes

    monkeypatch.setattr(s, "load_prices", flaky)
    monkeypatch.setattr(s, "load_tbill", lambda index, start: pd.Series(0.04, index=index))
    out, tbill, source = bot.load_signal_data(None, date(2026, 11, 30), pause=0)
    assert source == "yahoo" and calls["n"] == 2 and out.equals(closes)
    assert calls["threads"] is False      # the retry downloads one fund at a time


def test_both_sources_failing_names_both(monkeypatch):
    def broken(start, threads=True):
        raise ValueError("database is locked")

    class NoData:
        def daily_closes(self, *a, **k):
            raise RuntimeError("subscription does not permit querying recent SIP data")

    monkeypatch.setattr(s, "load_prices", broken)
    with pytest.raises(RuntimeError) as err:
        bot.load_signal_data(NoData(), date(2026, 11, 30), pause=0)
    assert "database is locked" in str(err.value) and "recent SIP data" in str(err.value)


def test_alpaca_backup_stops_before_the_last_15_minutes(monkeypatch):
    sent = {}
    broker = AlpacaBroker("key", "secret")

    def fake_request(method, url, params=None, **kw):
        sent.update(params)
        return {"bars": {"SPY": [{"t": "2026-11-27T05:00:00Z", "c": 100.0}]}}

    monkeypatch.setattr(broker, "_request", fake_request)
    broker.daily_closes(["SPY"], date(2026, 1, 2), end=pd.Timestamp.now(tz=NY).date())
    assert pd.Timestamp(sent["end"]) <= pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=15)
    broker.daily_closes(["SPY"], date(2026, 1, 2), end=date(2026, 11, 20))
    assert pd.Timestamp(sent["end"]) == pd.Timestamp("2026-11-21T05:00:00Z")


def test_crash_message_stays_on_one_line(tmp_path):
    bot.record_crash(RuntimeError('failed (403): {"message":"no"}\n'), True, log_dir=tmp_path,
                     now=pd.Timestamp("2026-11-30 11:22", tz=NY))
    lines = (tmp_path / "errors.csv").read_text().strip().splitlines()
    assert len(lines) == 2 and lines[1].endswith('{""message"":""no""}"')


def test_second_run_after_a_finished_day_changes_nothing(tmp_path):
    book = bot.LogBook(tmp_path)
    book.write_day({"date": "2026-12-01", "run_time": "11:20", "status": "traded: 7 orders"})
    book.save()
    row = bot.run(None, True, log_dir=tmp_path, now=pd.Timestamp("2026-12-01 12:47", tz=NY))
    assert row["status"] == "traded: 7 orders"          # broker=None: it never reached Alpaca
    assert bot.finished_today(bot.LogBook(tmp_path), date(2026, 12, 1))["run_time"] == "11:20"


def test_run_after_a_crash_is_allowed(tmp_path):
    bot.record_crash(RuntimeError("Yahoo failed"), True, log_dir=tmp_path,
                     now=pd.Timestamp("2026-12-01 11:20", tz=NY))
    assert bot.finished_today(bot.LogBook(tmp_path), date(2026, 12, 1)) is None


def test_v8_shadow_runs_its_rules_from_go_live():
    closes9, tbill, _ = make_data(end="2026-12-18")
    bars = lambda start, today: (closes9 * 0.999, closes9)  # noqa: E731
    out, _ = bot.shadow_equity("2026-12-14", date(2026, 12, 21), tbill, bars_fn=bars, v7_bars_fn=make_v7_bars)
    o7, c7 = make_v7_bars()
    rates = pd.Series(0.04, index=c7.index)
    direct = bot.v8_equity(pd.Timestamp("2026-12-14"), o7, c7, rates)
    assert out["v8"] == direct and 50_000 < direct < 150_000 and direct != 100_000.0
    assert direct != out["v7"]


# --- Dec 2, 2026: runs that start late, and a daily check of the backup data ---

def test_run_too_close_to_the_close_leaves_the_trade_for_the_next_run(tmp_path):
    data = make_data()
    broker = SimBroker(100_000, FUND_PRICES, trading_days(data, [date(2026, 12, 14), date(2026, 12, 15)]))
    real_clock = broker.clock
    broker.clock = lambda: {**real_clock(), "next_close": at("2026-12-14", 16, 0)}
    row = bot.run(broker, True, log_dir=tmp_path, now=at("2026-12-14", 15, 45), data=data,
                  dividend_fn=lambda sym: pd.Series(dtype=float), opens_fn=lambda syms: {}, timeout=0,
                  shadow_fn=lambda since, today, tbill: ({"v1": 1.0}, None))
    assert row["status"].startswith("blocked: under 30 minutes") and broker.sent == []
    assert json.loads((tmp_path / "state.json").read_text()).get("evaluated_week") != "2026W51"
    broker.clock = real_clock
    data2 = (pd.concat([data[0], data[0].iloc[[-1]].set_axis([pd.Timestamp("2026-12-14")])]),
             pd.concat([data[1], pd.Series([0.04], index=[pd.Timestamp("2026-12-14")])]), "yahoo")
    row2 = go(broker, tmp_path, "2026-12-15", data2)
    assert row2["status"].startswith("traded") and "catch-up" in row2["flags"]


def test_backup_check_compares_alpaca_with_yahoo(monkeypatch):
    closes, tbill, _ = make_data()
    monkeypatch.setattr(bot, "fred_tbill", lambda index, start: pd.Series(0.04, index=index))
    today = (closes.index[-1] + pd.Timedelta(days=1)).date()

    class Same:
        def daily_closes(self, symbols, start, end):
            return closes.iloc[-5:]

    class Off(Same):
        def daily_closes(self, symbols, start, end):
            return closes.iloc[-5:] * 1.02

    class Broken:
        def daily_closes(self, symbols, start, end):
            raise RuntimeError("Alpaca data request failed (403):\n recent SIP data")

    assert bot.backup_check(Same(), closes, today) == "ok"
    assert "differ by up to 2.0%" in bot.backup_check(Off(), closes, today)
    assert bot.backup_check(Broken(), closes, today) == "failed: Alpaca data request failed (403): recent SIP data"


# --- Dec 2, 2026: tell Miles (through GitHub's failure email) only when he should act ---

def test_attention_speaks_up_only_when_a_person_should_act():
    needs, msg = bot.attention(error=RuntimeError("Yahoo failed 3 times\n(database is locked)"))
    assert needs and "Press Run workflow" in msg and "\n" not in msg
    assert bot.attention({"status": "error: error during trading: timeout", "flags": ""})[0]
    assert "Do not press Run" in bot.attention({"status": "error: error during trading: x", "flags": ""})[1]
    assert bot.attention({"status": "blocked: data is from 2026-12-10, expected 2026-12-11", "flags": ""})[0]
    assert not bot.attention({"status": "blocked: 8 bot orders already sent this week", "flags": ""})[0]
    assert not bot.attention({"status": "blocked: under 30 minutes to the close, so trading moves to the next run",
                              "flags": ""})[0]
    assert bot.attention({"status": "traded: 8 orders", "flags": "not fully filled (price limit or partial fill): VOO"})[0]
    assert bot.attention({"status": "no-trade day", "flags": "backup data check failed: 403"})[0]
    assert not bot.attention({"status": "traded: 8 orders", "flags": "catch-up: first trading run of the week"})[0]
    assert not bot.attention({"status": "no-trade day", "flags": ""})[0]


def test_summary_goes_on_the_run_page(tmp_path, monkeypatch):
    path = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(path))
    bot.write_summary(True, "No trades: stale data.", {"status": "blocked: stale", "flags": ""})
    text = path.read_text()
    assert text.startswith("### Needs you") and "No trades: stale data." in text and "Flags: none" in text


def test_shadows_buy_on_a_midweek_go_live_day():
    idx = pd.bdate_range("2026-11-23", "2026-12-11")
    days = bot.shadow_days(idx, "2026-12-01")
    assert days[pd.Timestamp("2026-12-01")] and days[pd.Timestamp("2026-12-07")]
    assert not days[pd.Timestamp("2026-12-02")]
    closes9, tbill, _ = make_data(end="2026-12-18")
    bars = lambda start, today: (closes9 * 0.999, closes9)  # noqa: E731
    out, _ = bot.shadow_equity("2026-12-15", date(2026, 12, 17), tbill, bars_fn=bars, v7_bars_fn=make_v7_bars)
    cash_only = round(100_000 * (1 + 0.04 / 252) ** 2, 2)
    assert out["v2"] != pytest.approx(cash_only, abs=0.5)   # it bought on Tuesday, not held cash until Monday


# --- Dec 21, 2026: no false alarms from the drift band or from backup runs ---

def test_off_target_ignores_funds_left_inside_the_drift_band():
    # Dec 21 trade: EFA, EEM and IEF were not traded (score unchanged, drift under 2 points)
    targets = pd.Series(0.0, index=s.TICKERS)
    targets[["SPY", "EFA", "EEM", "TLT"]] = 0.098934
    targets[["VNQ"]] = 0.208527
    targets[["IEF", "DBC"]] = 0.197868
    current = targets.copy()
    current[["SPY", "EFA", "EEM", "IEF", "DBC"]] = [0.091329, 0.111567, 0.111426, 0.181925, 0.191088]
    traded = {"SPY", "VNQ", "TLT", "TIP", "DBC"}
    assert bot.off_target(current, targets, traded) == []
    current["SPY"] = 0.08                            # a traded fund that missed by 1.9 points still counts
    current["EFA"] = 0.125                           # an untraded fund past the 2-point band still counts
    assert bot.off_target(current, targets, traded) == ["SPY -1.9%", "EFA +2.6%"]


def test_backup_run_after_a_finished_day_exits_quietly(tmp_path, monkeypatch):
    book = bot.LogBook(tmp_path)
    book.write_day({"date": "2026-12-21", "run_time": "09:47", "status": "traded: 7 orders",
                    "flags": "more than 1 point off target after trading: SPY -1.9%"})
    book.save()
    row = bot.run(None, True, log_dir=tmp_path, now=pd.Timestamp("2026-12-21 10:17", tz=NY))
    assert row["repeat"] and bot.attention(row)[0]          # the first run's row would have alerted
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(sys, "argv", ["bot.py"])
    monkeypatch.setattr(bot, "AlpacaBroker", lambda *a: None)
    monkeypatch.setattr(bot, "run", lambda broker, trading_enabled: row)
    assert bot.main() == 0                                   # but the backup run stays quiet
    assert summary.read_text().startswith("### All good") and "changed nothing" in summary.read_text()


def test_off_target_message_says_the_orders_filled():
    needs, msg = bot.attention({"status": "traded: 7 orders", "flags": "more than 1 point off target after trading: SPY -1.9%"})
    assert needs and msg.startswith("Orders filled")


# --- Dec 23, 2026: Yahoo a day behind counts as a Yahoo failure ---

def test_yahoo_a_day_behind_falls_back_to_alpaca(monkeypatch):
    late = make_data(end="2026-12-21", n=300)[0]
    current = make_data(end="2026-12-22", n=300)[0]
    calls = {"n": 0}

    def yahoo(start, threads=True):
        calls["n"] += 1
        return late

    class Alpaca:
        def daily_closes(self, symbols, start, end):
            return current

    monkeypatch.setattr(s, "load_prices", yahoo)
    monkeypatch.setattr(s, "load_tbill", lambda index, start: pd.Series(0.04, index=index))
    monkeypatch.setattr(bot, "fred_tbill", lambda index, start: pd.Series(0.04, index=index))
    out, tbill, source = bot.load_signal_data(Alpaca(), date(2026, 12, 23), pause=0, last_day=date(2026, 12, 22))
    assert calls["n"] == bot.YAHOO_TRIES                       # Yahoo got its retries first
    assert source.startswith("alpaca+fred") and "before 2026-12-22" in source
    assert out.index[-1].date() == date(2026, 12, 22)
    # without a last_day (old behavior) the late data was accepted
    assert bot.load_signal_data(Alpaca(), date(2026, 12, 23), pause=0)[2] == "yahoo"
