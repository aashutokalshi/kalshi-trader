#!/usr/bin/env python3
import sys, os
sys.path.insert(0, '/root/.kalshi-trader')

# Load env vars from .env.kalshi
try:
    with open(os.path.expanduser('~/.env.kalshi')) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#'):
                if '=' in line:
                    key, val = line.split('=', 1)
                    os.environ[key.strip()] = val.strip()
except Exception as e:
    print(f"Warning: could not load env vars: {e}", file=sys.stderr)

from src.settle import settle

try:
    result = settle()
    print(f"SETTLEMENT_DONE {result}")
except Exception as e:
    print(f"SETTLEMENT_ERROR {e}", file=sys.stderr)
    sys.exit(1)