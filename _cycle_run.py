#!/usr/bin/env python3
import sys, traceback, time
sys.path.insert(0, '/root/.kalshi-trader')

start = time.time()
signals = executed = open_positions = 0
pnl = 0.0
status = 'OK'

try:
    from src.engine import run_cycle
    from src.evaluate import evaluate_strategies
    result = run_cycle()
    if isinstance(result, dict):
        signals = result.get('signals', 0)
        executed = result.get('executed', 0)
        open_positions = result.get('open_positions', 0)
        pnl = result.get('total_pnl', 0.0)
    evaluate_strategies()
except Exception as e:
    status = f'ERROR: {e}'
    traceback.print_exc()

elapsed = time.time() - start
print('=== KALSHI CYCLE SUMMARY ===')
print(f'Status: {status}')
print(f'Signals found: {signals}')
print(f'Executed: {executed}')
print(f'Open positions: {open_positions}')
print(f'P&L: ${pnl:.2f}')
print(f'Elapsed: {elapsed:.1f}s')
print('=== END ===')