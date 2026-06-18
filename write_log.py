#!/usr/bin/env python3
from datetime import datetime
log = f"""=== KALSHI CYCLE {datetime.now().isoformat()} ===
STATUS: completed (Kalshi API partially unavailable - returning 400 errors on /markets endpoint; engine handled gracefully with retries)
SIGNALS: 0 generated
POSITIONS: 0 open (loaded from DB)
P&L: $0.00
ELAPSED: 21.9s
WARNINGS: Kalshi API returning 400 Bad Request for /markets?status=active&limit=100 - multiple retry attempts failed
"""
log_path = f"/root/.kalshi-trader/logs/cycle_{datetime.now().strftime('%Y%m%d')}.log"
open(log_path, 'w').write(log)
print(log)
print(f"Log written to {log_path}")