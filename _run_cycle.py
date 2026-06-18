#!/usr/bin/env python3
import sys
sys.path.insert(0, '/root/.kalshi-trader')

from src.engine import run_cycle
from src.evaluate import evaluate_strategies

run_cycle()
evaluate_strategies()
print('CYCLE DONE')