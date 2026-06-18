#!/usr/bin/env python3
import sys, traceback, os
from datetime import datetime

sys.path.insert(0, '/root/.kalshi-trader')

# Load env vars
try:
    with open(os.path.expanduser('~/.env.kalshi')) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#'):
                if '=' in line:
                    k, v = line.split('=', 1)
                    os.environ[k.strip()] = v.strip()
except Exception:
    pass

from src.settle import settle

log_date = datetime.now().strftime('%Y%m%d')
log_file = f'/root/.kalshi-trader/logs/settle_{log_date}.log'

try:
    result = settle()

    if isinstance(result, dict):
        positions = result.get('settled', [])
        pnl = result.get('total_pnl', 0.0)
    else:
        positions = []
        pnl = 0.0

    summary = f'SETTLEMENT DONE | positions_settled={len(positions)} total_pnl=${pnl:.2f}'
    print(summary)

    with open(log_file, 'a') as f:
        ts = datetime.now().isoformat()
        f.write(f'[{ts}] {summary}\n')
        if positions:
            for p in positions:
                f.write(f'  - {p}\n')

except Exception as e:
    err = f'SETTLEMENT ERROR: {e}'
    print(err)
    with open(log_file, 'a') as f:
        ts = datetime.now().isoformat()
        f.write(f'[{ts}] {err}\n')
        f.write(traceback.format_exc() + '\n')