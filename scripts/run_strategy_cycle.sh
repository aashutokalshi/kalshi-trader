#!/bin/bash
# Run strategy cycle — scheduled every 15 minutes
cd /root/.kalshi-trader
export $(grep -v '^#' /root/.env.kalshi | grep -v '^$' | xargs) 2>/dev/null
python3 -c "
import sys; sys.path.insert(0, '.')
from scripts.strategy_cycle import *
" 2>&1 | tee -a /root/.kalshi-trader/logs/cycle_$(date +\%Y\%m\%d).log