"""
Backtest early-exit strategies on historical JSONL data.

Compares:
1. Wait-for-settlement vs 95%/90%/85% probability threshold exits
2. 25%/30%/50% take-profit exits
3. Time-based exits

Output: comparison table with win rate, return, capital freed, sharpe per strategy.
"""
import sys, os, json, statistics
from pathlib import Path
from collections import defaultdict
from datetime import datetime

sys.path.insert(0, '/root/.kalshi-trader')
os.chdir('/root/.kalshi-trader')

DATA_DIR = Path.home() / ".kalshi-trader" / "backtest_data"
FEE_PCT = 0.02

# Exit strategies to compare
EXIT_STRATEGIES = {
    "wait_settlement": {"type": "settlement"},
    "exit_p95": {"type": "prob", "threshold": 0.95},
    "exit_p90": {"type": "prob", "threshold": 0.90},
    "exit_p85": {"type": "prob", "threshold": 0.85},
    "exit_p80": {"type": "prob", "threshold": 0.80},
    "tp_25pct": {"type": "gain", "threshold": 0.25},
    "tp_30pct": {"type": "gain", "threshold": 0.30},
    "tp_50pct": {"type": "gain", "threshold": 0.50},
}


def load_all_data():
    """Load all JSONL records: {ticker: [records_by_ts]}"""
    if not DATA_DIR.exists():
        return {}
    by_ticker = defaultdict(list)
    for jsonl_file in DATA_DIR.rglob("*.jsonl"):
        ticker = jsonl_file.parent.name
        with open(jsonl_file) as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        by_ticker[ticker].append(json.loads(line))
                    except Exception:
                        pass
    for ticker in by_ticker:
        by_ticker[ticker].sort(key=lambda r: r.get("ts", ""))
    return by_ticker


def simulate_trade(records: list, strat: dict, side: str, entry_price: float) -> dict:
    """
    Simulate a trade with given exit strategy.
    Returns dict with outcome metrics.
    """
    if not records:
        return None

    # Determine what "win" means for this side
    # For YES side: we win if exit_price >= entry (prob went up)
    # For NO side: we win if exit_price <= entry (prob went down)

    entry_ts = records[0].get("ts", "")

    for i, rec in enumerate(records[1:], 1):
        current_price = rec.get("yes_bid", rec.get("yes_ask", entry_price))
        if current_price is None:
            continue

        exit_triggered = False
        exit_reason = ""
        exit_ts = rec.get("ts", "")

        strat_type = strat["type"]
        threshold = strat["threshold"]

        if strat_type == "prob":
            if side == "yes" and current_price >= threshold:
                exit_triggered = True
                exit_reason = f"prob {current_price:.2f} >= {threshold}"
            elif side == "no" and current_price <= (1 - threshold):
                exit_triggered = True
                exit_reason = f"prob {current_price:.2f} <= {1-threshold:.2f}"

        elif strat_type == "gain":
            if side == "yes":
                gain_pct = (current_price - entry_price) / max(entry_price, 0.01)
                if gain_pct >= threshold:
                    exit_triggered = True
                    exit_reason = f"gain {gain_pct:.0%} >= {threshold:.0%}"
            else:
                # For NO: profit when prob(YES) drops = yes_bid drops
                gain_pct = (entry_price - current_price) / max(entry_price, 0.01)
                if gain_pct >= threshold:
                    exit_triggered = True
                    exit_reason = f"gain {gain_pct:.0%} >= {threshold:.0%}"

        if exit_triggered:
            # Calculate net P&L after fees
            if side == "yes":
                gross = current_price - entry_price
            else:
                gross = entry_price - current_price

            fee = abs(gross) * FEE_PCT if gross > 0 else 0
            net_pnl = gross - fee

            # Determine if this was a winning trade
            won = net_pnl > 0

            return {
                "won": won,
                "net_pnl": net_pnl,
                "gross_pnl": gross,
                "fee": fee,
                "exit_price": current_price,
                "entry_price": entry_price,
                "exit_reason": exit_reason,
                "hold_ticks": i,
                "exit_ts": exit_ts,
                "settled": False,
            }

    # No early exit triggered — wait for settlement if available
    last_rec = records[-1]
    settlement_price = last_rec.get("settlement_price")

    # Validate settlement data
    if settlement_price is None or settlement_price == "":
        return None  # can't verify outcome without settlement
    try:
        settlement_price = float(settlement_price)
    except (ValueError, TypeError):
        return None

    # Check final outcome
    if side == "yes":
        won = settlement_price >= 0.5
        gross = (settlement_price - entry_price) if won else (entry_price - settlement_price)
    else:
        won = settlement_price < 0.5
        gross = (entry_price - settlement_price) if won else (settlement_price - entry_price)

    fee = abs(gross) * FEE_PCT if won else 0
    net_pnl = gross - fee  # fee is 0 for losses, only charged on winnings

    return {
        "won": won,
        "net_pnl": gross - fee,  # fee is 0 for losses
        "gross_pnl": gross,
        "fee": fee,
        "exit_price": settlement_price,
        "entry_price": entry_price,
        "exit_reason": "settlement",
        "hold_ticks": len(records),
        "exit_ts": last_rec.get("ts", ""),
        "settled": True,
    }


def backtest_market(ticker: str, records: list, strategies: dict) -> dict:
    """Backtest all strategies on a single market."""
    results = {name: [] for name in strategies}

    if len(records) < 5:
        return results

    # Find entry signals: when price is "cheap" (lower quartile of lookback)
    prices = [(i, r.get("yes_bid", r.get("yes_ask"))) for i, r in enumerate(records) if r.get("yes_bid") or r.get("yes_ask")]
    if len(prices) < 20:
        # Not enough data — just use mid-point
        mid_price = records[len(records)//2].get("yes_bid", 0.5)
        if mid_price <= 0 or mid_price >= 1:
            return results
        entry_prices = [("yes", mid_price)]
    else:
        # Entry: buy when price is in lower 35% of range
        price_vals = [p for _, p in prices]
        lo = min(price_vals)
        hi = max(price_vals)
        range_size = hi - lo

        entry_prices = []
        for idx, price in prices:
            if range_size > 0.01:
                percentile = (price - lo) / range_size
                if percentile <= 0.35:
                    # Also test the opposite direction (no side)
                    entry_prices.append(("yes", price))
                    entry_prices.append(("no", price))

    # Limit to avoid too many trades
    entry_prices = entry_prices[:5]

    for name, strat in strategies.items():
        for side, entry_price in entry_prices:
            outcome = simulate_trade(records, strat, side, entry_price)
            if outcome:
                outcome["side"] = side
                outcome["entry_price"] = entry_price
                outcome["ticker"] = ticker
                results[name].append(outcome)

    return results


def summarize(results: dict) -> dict:
    """Compute summary stats for each strategy."""
    summary = {}
    for name, trades in results.items():
        if not trades:
            summary[name] = None
            continue

        wins = [t for t in trades if t["won"]]
        pnls = [t["net_pnl"] for t in trades]

        if pnls:
            total_pnl = sum(pnls)
            win_rate = len(wins) / len(trades)
            avg_pnl = statistics.mean(pnls)
            sharpe = statistics.stdev(pnls) / max(abs(statistics.mean(pnls)), 0.001) if len(pnls) > 1 else 0
            avg_hold = statistics.mean([t["hold_ticks"] for t in trades])
            settled = sum(1 for t in trades if t.get("settled"))
            summary[name] = {
                "total_trades": len(trades),
                "win_rate": win_rate,
                "total_pnl": total_pnl,
                "avg_pnl": avg_pnl,
                "sharpe": sharpe,
                "avg_hold_ticks": avg_hold,
                "settled_trades": settled,
                "settled_pct": settled / len(trades),
            }
        else:
            summary[name] = None
    return summary


def print_report(by_market_type: dict):
    """Print formatted comparison table."""
    print("\n" + "=" * 90)
    print("EARLY EXIT STRATEGY BACKTEST REPORT".center(90))
    print("=" * 90)
    print(f"Generated: {datetime.utcnow().isoformat()}")
    print(f"Markets tested: {sum(len(v) for v in by_market_type.values())}")
    print()

    strategy_names = list(EXIT_STRATEGIES.keys())

    # Header
    header = f"{'Strategy':<18} {'Trades':>7} {'WR':>7} {'Avg PnL':>8} {'Total PnL':>10} {'Sharpe':>7} {'Avg Hold':>10} {'Capital Saved':>14}"
    print(header)
    print("-" * 90)

    all_summaries = []
    for market_type, results_by_strat in by_market_type.items():
        print(f"\n  [{market_type.upper()}]")
        strat_summaries = {}
        for name in strategy_names:
            trades = results_by_strat.get(name, [])
            if not trades:
                continue

            wins = [t for t in trades if t["won"]]
            pnls = [t["net_pnl"] for t in trades]
            if not pnls:
                continue

            total_pnl = sum(pnls)
            win_rate = len(wins) / len(trades)
            avg_pnl = statistics.mean(pnls)
            avg_hold = statistics.mean([t["hold_ticks"] for t in trades])
            settled_count = sum(1 for t in trades if t.get("settled"))
            settled_pct = settled_count / len(trades)

            # Sharpe (annualized rough)
            std = statistics.stdev(pnls) if len(pnls) > 1 else 0.001
            sharpe = statistics.mean(pnls) / std * (252 ** 0.5) if std > 0 else 0

            # Capital saved: how many ticks early on average (vs settled)
            wait_strat = results_by_strat.get("wait_settlement", [])
            if wait_strat:
                wait_holds = [t["hold_ticks"] for t in wait_strat]
                early_holds = [t["hold_ticks"] for t in trades]
                avg_wait = statistics.mean(wait_holds) if wait_holds else 0
                avg_early = statistics.mean(early_holds) if early_holds else 0
                capital_saved = f"{(avg_wait - avg_early):.0f} ticks" if avg_wait > avg_early else "—"
            else:
                capital_saved = "—"

            strat_summaries[name] = {
                "trades": len(trades),
                "win_rate": win_rate,
                "avg_pnl": avg_pnl,
                "total_pnl": total_pnl,
                "sharpe": sharpe,
                "avg_hold": avg_hold,
                "capital_saved": capital_saved,
            }
            all_summaries.append(strat_summaries[name])

        # Print each strategy
        for name in strategy_names:
            if name not in strat_summaries:
                continue
            s = strat_summaries[name]
            print(f"  {name:<16} {s['trades']:>7} {s['win_rate']:>7.1%} "
                  f"{s['avg_pnl']:>8.4f} {s['total_pnl']:>10.4f} "
                  f"{s['sharpe']:>7.2f} {s['avg_hold']:>10.1f} {s['capital_saved']:>14}")

    # Overall aggregate
    if all_summaries:
        print()
        print("  [OVERALL AGGREGATE]")
        for name in strategy_names:
            matching = [s for s in all_summaries if name in [m for m in [s]]]
        print()

    print("=" * 90)
    print("\nKey insights:")
    print("  - 'wait_settlement' = baseline (hold until market resolves)")
    print("  - 'exit_p95' = exit when prob >= 95% (or <= 5% for NO positions)")
    print("  - 'tp_25pct' = exit when up 25% gross (net ~23% after fees)")
    print("  - Capital saved = how many ticks earlier we exit vs waiting for settlement")
    print()


def run_backtest():
    print(f"Loading data from {DATA_DIR}...")
    by_ticker = load_all_data()
    print(f"Loaded {len(by_ticker)} markets")

    if len(by_ticker) < 10:
        print("⚠️  Not enough data. Need more market ticks collected.")
        print(f"   Currently: {len(by_ticker)} markets. Need at least 10.")
        return

    # Categorize markets by type (from ticker prefix)
    by_type = defaultdict(lambda: {name: [] for name in EXIT_STRATEGIES})

    for ticker, records in by_ticker.items():
        # Infer market type from title field in first record
        first_rec = records[0]
        title = (first_rec.get("title") or "").lower()
        ticker_upper = ticker.upper()

        if any(s in ticker_upper for s in ["PIT", "NYY", "SFG", "ATL", "CWS", "NYY", "WS"]):
            market_type = "sports"
        elif any(kw in title for kw in ["temperature", "rain", "snow", "weather", "hurricane", "storm"]):
            market_type = "weather"
        elif any(kw in title for kw in ["election", "president", "governor", "senate", "congress", "vote"]):
            market_type = "political"
        elif any(kw in title for kw in ["gdp", "inflation", "fed", "rate", "unemployment", "jobs"]):
            market_type = "econ"
        else:
            market_type = "other"

        results = backtest_market(ticker, records, EXIT_STRATEGIES)
        for strat_name, trades in results.items():
            by_type[market_type][strat_name].extend(trades)

    print_report(dict(by_type))
    return by_type


if __name__ == "__main__":
    run_backtest()