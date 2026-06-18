#!/usr/bin/env python3
"""Kalshi trading cycle runner — cron-safe with graceful error handling."""
import sys
import os
import traceback
from datetime import datetime

sys.path.insert(0, os.path.dirname(__file__))

LOGDIR = os.path.join(os.path.dirname(__file__), "logs")
os.makedirs(LOGDIR, exist_ok=True)
LOGFILE = os.path.join(LOGDIR, f"cycle_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")

def log(msg):
    ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    line = f"[{ts}] {msg}"
    print(line)
    try:
        with open(LOGFILE, "a") as f:
            f.write(line + "\n")
    except Exception:
        pass

log("=== KALSHI TRADING CYCLE START ===")

try:
    from src.engine import run_cycle
    from src.evaluate import evaluate_strategies

    summary = run_cycle()
    evaluate_strategies()

    log("CYCLE DONE")
    log(f"SUMMARY: cycle_id={summary['cycle_id']}")
    log(f"SUMMARY: signals_found={summary['signals']}")
    log(f"SUMMARY: executed={summary['executed']}")
    log(f"SUMMARY: open_positions={summary['open_positions']}")
    log(f"SUMMARY: total_pnl=${summary['total_pnl']:.4f}")
    log(f"SUMMARY: elapsed_s={summary['elapsed_s']}s")
    log("=== CYCLE COMPLETE ===")

    print("CYCLE_DONE_SUMMARY:" + str(summary))

except Exception as e:
    log(f"ERROR: {type(e).__name__}: {e}")
    traceback.print_exc()
    log("=== CYCLE FAILED ===")
    sys.exit(1)