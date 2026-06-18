#!/usr/bin/env python3
import os, sys
sys.path.insert(0, '/root/.kalshi-trader')

# Load env vars
with open(os.path.expanduser('~/.env.kalshi')) as f:
    for line in f:
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            k, v = line.split('=', 1)
            os.environ[k] = v

from src.spawn import spawn
spawn()