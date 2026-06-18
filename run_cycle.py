#!/usr/bin/env python3
import sys, time, os

os.chdir('/root/.kalshi-trader')
sys.path.insert(0, '.')

# Load env
try:
    with open(os.path.expanduser('~/.env.kalshi')) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#'):
                k, _, v = line.partition('=')
                os.environ[k] = v
except Exception:
    pass

from src.engine import run_cycle
from src.evaluate import evaluate_strategies

start = time.time()
try:
    run_cycle()
    evaluate_strategies()
    elapsed = time.time() - start
    print(f'CYCLE DONE in {elapsed:.1f}s')
except Exception as e:
    import traceback
    elapsed = time.time() - start
    traceback.print_exc()
    print(f'CYCLE ERROR after {elapsed:.1f}s: {e}')