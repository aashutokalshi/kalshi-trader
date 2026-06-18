#!/bin/bash
# Early-exit manager — runs frequently to free funds before settlement
cd /root/.kalshi-trader
export $(grep -v '^#' /root/.env.kalshi | grep -v '^$' | xargs) 2>/dev/null
python3 -c "
import sys; sys.path.insert(0, '.')
from src.exit_manager import run_exit_manager
run_exit_manager()
" 2>&1 | tee -a /root/.kalshi-trader/logs/exit_$(date +\%Y\%m\%d).log
