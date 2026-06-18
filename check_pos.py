#!/usr/bin/env python3
import sqlite3, os

db = os.path.expanduser('~/.kalshi-trader/positions.db')
if os.path.exists(db):
    conn = sqlite3.connect(db)
    c = conn.cursor()
    c.execute('SELECT COUNT(*) FROM positions WHERE status = "open"')
    open_pos = c.fetchone()[0]
    c.execute('SELECT SUM(pnl) FROM positions')
    total_pnl = c.fetchone()[0]
    conn.close()
    print(f"Open positions: {open_pos}")
    print(f"Total PnL: {total_pnl}")
else:
    print("No positions DB found")