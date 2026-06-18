#!/bin/bash
# Health check — every 30 minutes
cd /root/.kalshi-trader
export $(grep -v '^#' /root/.env.kalshi | grep -v '^$' | xargs) 2>/dev/null

ERRORS=0

# Check Supabase
python3 -c "
import sys; sys.path.insert(0, '.')
from src.db import get_supabase
try:
    supabase = get_supabase()
    supabase.table('strategies').select('id').limit(1).execute()
    print('OK')
except Exception as e:
    print(f'FAIL: {e}')
    sys.exit(1)
" >> /root/.kalshi-trader/logs/health.log 2>&1 || ERRORS=$((ERRORS+1))

# Check Kalshi API
python3 -c "
import sys; sys.path.insert(0, '.')
from src.kalshi_client import KalshiClient
try:
    client = KalshiClient()
    if client.ping():
        print('OK')
    else:
        print('FAIL: ping failed')
        sys.exit(1)
except Exception as e:
    print(f'FAIL: {e}')
    sys.exit(1)
" >> /root/.kalshi-trader/logs/health.log 2>&1 || ERRORS=$((ERRORS+1))

echo "[$(date)] Health check: $ERRORS errors" >> /root/.kalshi-trader/logs/health.log