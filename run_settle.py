#!/usr/bin/env python3
import sys
import os
import json
from datetime import datetime

# Load env vars
try:
    with open(os.path.expanduser("~/.env.kalshi")) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#'):
                if '=' in line:
                    key, val = line.split('=', 1)
                    os.environ[key.strip()] = val.strip()
except Exception as e:
    print(f"WARN: Could not load env file: {e}", file=sys.stderr)

sys.path.insert(0, '/root/.kalshi-trader')

try:
    from src.settle import settle
    result = settle()

    log_file = f"/root/.kalshi-trader/logs/settle_{datetime.now().strftime('%Y%m%d')}.log"
    with open(log_file, "a") as f:
        f.write(f"\n=== {datetime.now().isoformat()} ===\n")
        if isinstance(result, dict):
            f.write(json.dumps(result, indent=2) + "\n")
        else:
            f.write(str(result) + "\n")

    # Extract summary fields if available
    positions_settled = result.get('positions_settled', result.get('positions', 'N/A')) if isinstance(result, dict) else 'N/A'
    total_pnl = result.get('total_pnl', result.get('pnl', result.get('p&L', 'N/A'))) if isinstance(result, dict) else 'N/A'

    print(f"SETTLEMENT DONE | Positions settled: {positions_settled} | Total P&L: {total_pnl}")

except Exception as e:
    log_file = f"/root/.kalshi-trader/logs/settle_{datetime.now().strftime('%Y%m%d')}.log"
    with open(log_file, "a") as f:
        f.write(f"\n=== {datetime.now().isoformat()} ===\n")
        f.write(f"ERROR: {str(e)}\n")
    print(f"SETTLEMENT ERROR: {e}", file=sys.stderr)
    sys.exit(0)  # Don't crash the cron job