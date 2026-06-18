#!/usr/bin/env python3
"""Run Kalshi trading cycle from cron."""
import sys, os, time, traceback

# Ensure project root on path
sys.path.insert(0, '/root/.kalshi-trader')

# Load env vars from .env.kalshi if present
env_file = os.path.expanduser('~/.env.kalshi')
if os.path.exists(env_file):
    with open(env_file) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#'):
                if '=' in line:
                    key, val = line.split('=', 1)
                    os.environ[key] = val

from src.engine import run_cycle
from src.evaluate import evaluate_strategies

start = time.time()
log_lines = []

try:
    ts = time.strftime('%Y-%m-%d %H:%M:%S')
    log_lines.append(f'=== KALSHI CYCLE START {ts} ===')

    result = run_cycle()

    if isinstance(result, dict):
        log_lines.append(f'Signals found: {result.get("signals", 0)}')
        log_lines.append(f'Executed: {result.get("executed", 0)}')
        log_lines.append(f'Open positions: {result.get("open_positions", 0)}')
        log_lines.append(f'P&L: ${result.get("total_pnl", 0.0):.2f}')
        log_lines.append(f'Cycle elapsed: {result.get("elapsed_s", 0.0):.1f}s')
    else:
        log_lines.append(f'Unexpected result type: {type(result)} -> {result}')

    # Evaluate strategies (no return value, prints directly)
    try:
        evaluate_strategies()
    except Exception as eval_err:
        log_lines.append(f'Evaluation error: {eval_err}')

    log_lines.append(f'=== CYCLE DONE {time.strftime("%Y-%m-%d %H:%M:%S")} ===')

except Exception as e:
    log_lines.append(f'ERROR: {str(e)}')
    log_lines.append(traceback.format_exc())

elapsed_total = time.time() - start
log_lines.append(f'Total elapsed: {elapsed_total:.1f}s')

# Write to log file
log_dir = '/root/.kalshi-trader/logs'
os.makedirs(log_dir, exist_ok=True)
log_file = f'{log_dir}/cycle_{time.strftime("%Y%m%d")}.log'
with open(log_file, 'a') as f:
    f.write('\n'.join(log_lines) + '\n')

# Print to stdout for cron capture
print('\n'.join(log_lines))