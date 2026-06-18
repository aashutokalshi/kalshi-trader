#!/bin/bash
set -e
cd /root/.kalshi-trader
mkdir -p logs
export $(grep -v '^#' ~/.env.kalshi 2>/dev/null | grep -v '^$' | xargs) 2>/dev/null || true
LOGFILE="logs/cycle_$(date +%Y%m%d).log"

python3 -c "
import sys, time, traceback
sys.path.insert(0, '.')
from src.engine import run_cycle
from src.evaluate import evaluate_strategies

start = time.time()
try:
    run_cycle()
    evaluate_strategies()
    elapsed = time.time() - start
    print(f'CYCLE DONE in {elapsed:.1f}s')
except Exception as e:
    elapsed = time.time() - start
    print(f'CYCLE ERROR after {elapsed:.1f}s: {e}')
    traceback.print_exc()
" 2>&1 | tee "$LOGFILE"