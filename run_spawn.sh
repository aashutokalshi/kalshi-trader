#!/bin/bash
cd /root/.kalshi-trader
export $(grep -v '^#' ~/.env.kalshi | grep -v '^$' | xargs) 2>/dev/null
python3 -c "
import sys
sys.path.insert(0, '.')
from src.spawn import spawn
spawn()
" 2>&1 | tee logs/spawn_$(date +%Y%m%d).log
echo "Exit: $?"