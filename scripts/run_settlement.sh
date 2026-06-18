#!/bin/bash
# Run settlement processor — every 5 minutes
cd /root/.kalshi-trader
export $(grep -v '^#' /root/.env.kalshi | grep -v '^$' | xargs) 2>/dev/null
python3 -c "
import sys; sys.path.insert(0, '.')
from src.settle import settle; settle()
" 2>&1 | tee -a /root/.kalshi-trader/logs/settle_$(date +\%Y\%m\%d).log