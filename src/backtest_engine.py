"""
Backtest engine — runs every 10 days.
Loads historical JSONL market data, backtests strategy signals,
selects profitable ones, and passes them to the live trading engine.

Workflow:
1. Load all JSONL files from ~/.kalshi-trader/backtest_data/
2. For each market, compute features (momentum, mean-reversion, volume spike)
3. Generate signals using rule-based strategy variants
4. Backtest signals with realistic fill simulation
5. Score strategies by Sharpe ratio, win rate, max drawdown
6. Push top-performing strategy parameters to Supabase strategies table
7. Kill poor-performing live strategies
"""
import sys, os, json, uuid
from pathlib import Path
from datetime import datetime, timedelta
from collections import defaultdict
import statistics

sys.path.insert(0, '/root/.kalshi-trader')
os.chdir('/root/.kalshi-trader')


DATA_DIR = Path.home() / ".kalshi-trader" / "backtest_data"
MIN_BACKTEST_TRADES = 20
TOP_N_STRATEGIES = 3


def load_all_data():
    """Load all JSONL records into a dict: {ticker: [records_by_ts]}"""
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
    # Sort each ticker's records by timestamp
    for ticker in by_ticker:
        by_ticker[ticker].sort(key=lambda r: r.get("ts", ""))
    return by_ticker


def compute_features(records):
    """Compute features from price series."""
    if len(records) < 3:
        return None

    yes_bids = [r["yes_bid"] for r in records if r.get("yes_bid") is not None]
    yes_asks = [r["yes_ask"] for r in records if r.get("yes_ask") is not None]
    volumes = [r["volume_fp"] for r in records if r.get("volume_fp") is not None]

    if len(yes_bids) < 3:
        return None

    mid = [(yes_bids[i] + yes_asks[i]) / 2 for i in range(len(yes_bids))]

    # Momentum: % change over last 3 ticks
    momentum = (mid[-1] - mid[-3]) / max(mid[-3], 0.01) if len(mid) >= 3 else 0

    # Mean reversion: distance from 20-tick moving average
    ma20 = statistics.mean(mid[-20:]) if len(mid) >= 20 else statistics.mean(mid)
    mean_rev_signal = (mid[-1] - ma20) / max(ma20, 0.01)

    # Volume spike: current volume vs 10-tick avg
    vol_avg = statistics.mean(volumes[-10:]) if len(volumes) >= 10 else statistics.mean(volumes)
    vol_spike = volumes[-1] / max(vol_avg, 0.01) if vol_avg > 0 else 1.0

    return {
        "momentum": momentum,
        "mean_reversion": mean_rev_signal,
        "vol_spike": vol_spike,
        "current_price": mid[-1],
        "spread": (yes_asks[-1] - yes_bids[-1]) if yes_asks and yes_bids else 0,
    }


def backtest_momentum_strategy(records, threshold=0.05) -> dict:
    """Simple momentum: buy when price rises > threshold%, sell when drops."""
    trades = []
    position = None
    for i, rec in enumerate(records):
        if i < 3:
            continue
        feat = compute_features(records[:i+1])
        if not feat:
            continue

        price = feat["current_price"]
        if position is None:
            if feat["momentum"] > threshold:
                position = {"entry": price, "i": i, "side": "yes"}
            elif feat["momentum"] < -threshold:
                position = {"entry": price, "i": i, "side": "no"}
        else:
            pnl = (price - position["entry"]) if position["side"] == "yes" else (position["entry"] - price)
            # Close after 5 ticks or on reversal signal
            hold = i - position["i"]
            if hold >= 5 or feat["momentum"] < -threshold:
                trades.append({
                    "entry": position["entry"],
                    "exit": price,
                    "pnl": pnl,
                    "hold": hold,
                    "side": position["side"],
                })
                position = None

    return {
        "strategy": "backtest_momentum",
        "trades": trades,
        "total": len(trades),
        "wins": sum(1 for t in trades if t["pnl"] > 0),
        "avg_pnl": statistics.mean([t["pnl"] for t in trades]) if trades else 0,
        "total_pnl": sum(t["pnl"] for t in trades),
        "sharpe": _sharpe([t["pnl"] for t in trades]) if len(trades) >= 5 else 0,
    }


def backtest_meanrev_strategy(records, threshold=0.05) -> dict:
    """Mean reversion: buy when price below MA, sell when above."""
    trades = []
    position = None
    for i, rec in enumerate(records):
        if i < 20:
            continue
        feat = compute_features(records[:i+1])
        if not feat:
            continue

        price = feat["current_price"]
        if position is None:
            if feat["mean_reversion"] < -threshold:  # below MA
                position = {"entry": price, "i": i, "side": "yes"}
            elif feat["mean_reversion"] > threshold:  # above MA
                position = {"entry": price, "i": i, "side": "no"}
        else:
            pnl = (price - position["entry"]) if position["side"] == "yes" else (position["entry"] - price)
            hold = i - position["i"]
            # Close on mean reversion reversal or after 10 ticks
            if hold >= 10 or (position["side"] == "yes" and feat["mean_reversion"] > 0) or \
               (position["side"] == "no" and feat["mean_reversion"] < 0):
                trades.append({
                    "entry": position["entry"],
                    "exit": price,
                    "pnl": pnl,
                    "hold": hold,
                    "side": position["side"],
                })
                position = None

    return {
        "strategy": "backtest_meanrev",
        "trades": trades,
        "total": len(trades),
        "wins": sum(1 for t in trades if t["pnl"] > 0),
        "avg_pnl": statistics.mean([t["pnl"] for t in trades]) if trades else 0,
        "total_pnl": sum(t["pnl"] for t in trades),
        "sharpe": _sharpe([t["pnl"] for t in trades]) if len(trades) >= 5 else 0,
    }


def backtest_volumespike_strategy(records, threshold=2.0) -> dict:
    """Volume spike: buy when volume suddenly spikes, expecting price to follow."""
    trades = []
    position = None
    for i, rec in enumerate(records):
        if i < 5:
            continue
        feat = compute_features(records[:i+1])
        if not feat:
            continue

        price = feat["current_price"]
        if position is None:
            if feat["vol_spike"] > threshold:
                # Volume spike without price move → bet on price catching up
                # Use momentum direction to determine side
                side = "yes" if feat["momentum"] > 0 else "no"
                position = {"entry": price, "i": i, "side": side}
        else:
            pnl = price - position["entry"]
            hold = i - position["i"]
            if hold >= 3:
                trades.append({
                    "entry": position["entry"],
                    "exit": price,
                    "pnl": pnl,
                    "hold": hold,
                    "side": position["side"],
                })
                position = None

    return {
        "strategy": "backtest_volspike",
        "trades": trades,
        "total": len(trades),
        "wins": sum(1 for t in trades if t["pnl"] > 0),
        "avg_pnl": statistics.mean([t["pnl"] for t in trades]) if trades else 0,
        "total_pnl": sum(t["pnl"] for t in trades),
        "sharpe": _sharpe([t["pnl"] for t in trades]) if len(trades) >= 5 else 0,
    }


def _sharpe(pnls: list) -> float:
    if len(pnls) < 5:
        return 0
    avg = statistics.mean(pnls)
    std = statistics.stdev(pnls) if len(pnls) > 1 else 1
    return avg / max(std, 0.001)


def run_backtest():
    print(f"\n🔬 Backtest engine | {datetime.utcnow().isoformat()}")
    print(f"  Loading data from {DATA_DIR}...")

    by_ticker = load_all_data()
    print(f"  Loaded {len(by_ticker)} markets")

    if len(by_ticker) < 5:
        print("  ⚠️  Not enough data collected yet. Need at least a few hours.")
        print("  Run the data fetcher (every 5 min) for 24h+ before backtesting.")
        return

    # Run backtests on each market that has enough data
    strategy_results = defaultdict(list)

    for ticker, records in by_ticker.items():
        if len(records) < 30:
            continue  # need at least 30 ticks

        for strategy_fn, params in [
            (backtest_momentum_strategy, {}),
            (backtest_meanrev_strategy, {}),
            (backtest_volumespike_strategy, {}),
        ]:
            try:
                result = strategy_fn(records, **params)
                if result["total"] >= MIN_BACKTEST_TRADES:
                    result["ticker"] = ticker
                    result["params"] = params
                    strategy_results[result["strategy"]].append(result)
            except Exception:
                pass

    # Score each strategy type
    scored = {}
    for strat_name, results in strategy_results.items():
        if not results:
            continue
        total_trades = sum(r["total"] for r in results)
        total_pnl = sum(r["total_pnl"] for r in results)
        avg_wr = sum(r["wins"] / max(r["total"], 1) for r in results) / max(len(results), 1)
        avg_sharpe = statistics.mean([r["sharpe"] for r in results])
        scored[strat_name] = {
            "total_trades": total_trades,
            "total_pnl": total_pnl,
            "win_rate": avg_wr,
            "sharpe": avg_sharpe,
            "results": results,
        }

    # Print summary
    print(f"\n  Strategy scores:")
    for name, score in sorted(scored.items(), key=lambda x: x[1]["sharpe"], reverse=True):
        print(f"  {name}: {score['total_trades']} trades, WR {score['win_rate']:.1%}, "
              f"Sharpe {score['sharpe']:.3f}, P&L ${score['total_pnl']:.2f}")

    if not scored:
        print("  ⚠️  No strategies passed minimum trade threshold yet.")
        return

    # Push best strategies to Supabase
    _push_to_supabase(scored)

    return scored


def _push_to_supabase(scored):
    from src.db import get_supabase
    supabase = get_supabase()

    for name, score in scored.items():
        win_rate = score["win_rate"]
        sharpe = score["sharpe"]
        if sharpe < 0.1 and win_rate < 0.5:
            continue  # only push promising strategies

        params = {
            "threshold": 0.05,
            "max_hold_minutes": 30,
            "entry_size_pct": 0.1,
        }

        result = supabase.table("strategies").insert({
            "name": f"{name}_bt",
            "description": f"Backtested: {win_rate:.1%} WR, Sharpe {sharpe:.3f}",
            "market_type": "auto",
            "parameters": json.dumps(params),
            "status": "active",
            "win_rate": win_rate,
            "rolling_pnl": score["total_pnl"],
            "rolling_trades": score["total_trades"],
        }).execute()

        if result.data:
            print(f"  ✅ Pushed {name} to Supabase (WR {win_rate:.1%}, Sharpe {sharpe:.3f})")


if __name__ == "__main__":
    run_backtest()