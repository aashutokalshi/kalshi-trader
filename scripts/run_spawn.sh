#!/bin/bash
# Strategy spawner — every 2 hours
cd /root/.kalshi-trader
export $(grep -v '^#' /root/.env.kalshi | grep -v '^$' | xargs) 2>/dev/null
python3 -c "
import sys; sys.path.insert(0, '.')
from src.spawn import spawn; spawn()
" 2>&1 | tee -a /root/.kalshi-trader/logs/spawn_$(date +\%Y\%m\%d).log