#!/bin/bash
cd /root/.kalshi-trader
export $(grep -v '^#' ~/.env.kalshi 2>/dev/null | grep -v '^$' | xargs)
python3 -c "
import sys
sys.path.insert(0, '.')
from src.settle import settle
settle()
print('SETTLEMENT DONE')
"