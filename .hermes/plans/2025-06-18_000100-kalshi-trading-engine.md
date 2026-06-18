# Kalshi Trading Engine — Build Plan

**Goal:** Overnight build of a live trading system that develops strategies, paper-trades them on Kalshi, logs everything to Supabase, and improves overnight.

**Stack:** Python, Kalshi API, Supabase, cron jobs, Claude Code / subagents

---

## PHASE 1: Infrastructure (Tasks 1-3)

### Task 1: Env bootstrap + project install
- Source `~/.env.kalshi` into active shell
- Create `requirements.txt` with: `requests`, `python-dotenv`, `supabase`, `psycopg2-binary`, `pandas`, `numpy`, `schedule`, `pytz`
- Create `src/config.py` — load all env vars, export as singleton `Config`
- Verify: `python -c "from src.config import Config; print(Config.KALSHI_API_KEY)"` — should print key

### Task 2: Supabase schema setup
- Create `scripts/setup_supabase.sql` — tables:
  - `strategies` (id, name, description, market_type, parameters JSONB, created_at, status, total_pnl, win_rate)
  - `trades` (id, strategy_id, market_id, side, qty, entry_price, settlement_price, realized_pnl, timestamp, status)
  - `market_snapshots` (id, market_id, question, yes_bid, yes_ask, volume, timestamp)
  - `daily_summary` (id, date, strategy_id, total_trades, gross_pnl, net_pnl)
- Create `scripts/db.py` — `get_supabase_client()` → returns `create_client`
- Create `scripts/init_db.py` — run the SQL via direct PostgreSQL connection

### Task 3: Core Kalshi client
- Create `src/kalshi_client.py` — wraps Kalshi REST API
  - `get_markets(status="active", limit=100)` → list of market dicts
  - `get_market_ticker(market_id)` → {yes_bid, yes_ask, volume, last_close}
  - `get_market_history(market_id)` → OHLC-like history
  - `place_order(market_id, side, price, qty)` → order result (paper, no real fills)
- Create `src/ws_client.py` — Kalshi WebSocket for real-time ticker
  - `subscribe(market_ids)` → stream price updates
  - `get_quote(market_id)` → current yes_bid/yes_ask

---

## PHASE 2: Strategy Library (Tasks 4-8)

### Task 4: Market scanner
- Create `src/scanner.py` — `MarketScanner`
  - Fetch all active markets, categorize by type (weather/sports/politics/economy)
  - Filter: settlement within 15 days, volume > $10k, spread < 15 cents
  - `get_tradeable_markets()` → filtered DataFrame

### Task 5: Strategy — Weather momentum
- `src/strategies/weather_momentum.py`
- Watch NWS API for forecast changes (temp, precipitation probability)
- When forecast shifts > X%, check Kalshi weather markets for same event
- Entry: if Kalshi price lags the forecast update, bet the direction
- Exit: when price converges or time > 2h, whichever first

### Task 6: Strategy — Sports momentum  
- `src/strategies/sports_momentum.py`
- Poll ESPN API for live game scores / quarter changes
- Watch Kalshi 1H/2H/quarter markets react with delay
- Entry: if score changes but Kalshi price hasn't moved yet
- Exit: 30 min before game ends or 5% stop-loss

### Task 7: Strategy — Odds arb / cross-venue
- `src/strategies/odds_arb.py`
- Compare Kalshi YES price vs external odds API implied probability
- Entry: if discrepancy > 5% edge after fees
- Exit: on settlement or when gap closes

### Task 8: Strategy — Polymarket cross-venue
- `src/strategies/polymarket_arb.py`
- Compare same/similar markets on Polymarket vs Kalshi
- Entry: price divergence > 3 cents on equivalent outcomes
- Exit: when prices converge

---

## PHASE 3: Trading Engine Core (Tasks 9-12)

### Task 9: Portfolio & position tracker
- `src/portfolio.py`
- `Portfolio` class: tracks open positions, running P&L, exposure limits
- Max 5 concurrent trades, max $500 per trade (paper)
- `check_risk()` → reject trades that breach limits

### Task 10: Paper trading engine
- `src/engine.py`
- `TradingEngine` — orchestrates: scanner → strategy signals → risk check → order execution → log
- All orders go to `kalshi_client.place_order()` (paper mode)
- Log every signal, every order, every settlement to Supabase
- Track: entry price, current mark, unrealized P&L, realized on close

### Task 11: Backfill market data
- `scripts/backfill.py`
- On startup, fetch last 7 days of market snapshots for all active markets
- Store in `market_snapshots` table
- This gives strategies historical context on first run

### Task 12: Settlement loop
- `src/settle.py`
- Cron every 5 min: check for closed markets
- Fetch settlement prices, calculate realized P&L, update `trades` and `strategies` tables
- Record daily summaries

---

## PHASE 4: Automation & Scheduling (Tasks 13-15)

### Task 13: Main strategy loop cron
- `scripts/run_strategy_cycle.sh` — wrapper bash script
- `scripts/strategy_cycle.py` — the Python entrypoint
- Task: scan markets → generate signals → execute via engine → log results
- Schedule: every 15 mins via `cronjob` tool

### Task 14: Settlement processor cron
- `scripts/run_settlement.sh`
- Schedule: every 5 min via `cronjob` tool

### Task 15: Health monitor cron
- `scripts/run_health.sh`
- Check: Supabase reachable, Kalshi API responding, no crashed processes
- Alert: if anything is wrong, post to Telegram/home channel

---

## PHASE 5: Strategy Improvement (Tasks 16+)

Every 15-min cycle also triggers:
- Review last 10 trades per strategy — what's working?
- Adjust strategy parameters (lookback windows, thresholds, entry sizing)
- Kill strategies with < 40% win rate over 20+ trades, spawn alternatives
- Log strategy version + parameters so we can trace what changed

### Task 16: Strategy evaluator
- `src/evaluate.py`
- Per strategy: calculate win rate, avg hold time, Sharpe-ish ratio, max drawdown
- Update `strategies` table with performance metrics
- Kill signal: if rolling 20-trade P&L < -30%, deactivate strategy

### Task 17: Dynamic strategy spawner
- `src/spawn.py`
- On startup and every 2h: look at current market catalog
- If market segment lacks active strategy, spawn a new one with random params
- Log new strategy to DB with status="active"

---

## Files to create

```
~/.kalshi-trader/
  requirements.txt
  src/
    __init__.py
    config.py          # env loader
    kalshi_client.py   # REST API
    ws_client.py       # WebSocket
    scanner.py         # market scanner
    portfolio.py       # position tracker
    engine.py          # trading engine
    settle.py          # settlement processor
    evaluate.py        # strategy evaluator
    spawn.py           # dynamic strategy spawner
    strategies/
      __init__.py
      weather_momentum.py
      sports_momentum.py
      odds_arb.py
      polymarket_arb.py
  scripts/
    init_db.py         # setup Supabase tables
    backfill.py        # historical data
    strategy_cycle.py  # 15-min runner
    run_strategy_cycle.sh
    run_settlement.sh
    run_health.sh
  tests/
    test_kalshi_client.py
    test_engine.py
    test_strategies.py
  .env                 # copy of ~/.env.kalshi for the project
```

---

## Cron schedule (6 jobs)

| Job | Schedule | Script |
|---|---|---|
| Strategy cycle | `*/15 * * * *` | `run_strategy_cycle.sh` |
| Settlement | `*/5 * * * *` | `run_settlement.sh` |
| Health check | `*/30 * * * *` | `run_health.sh` |
| Strategy eval | `*/15 * * * *` | (called inside strategy cycle) |
| Strategy spawner | `0 */2 * * *` | (every 2h) |
| Backfill | Once on startup | (manual trigger) |

---

## API Keys needed

Already have:
- `~/.env.kalshi` — Kalshi, Supabase, Odds API, NewsData, OpenWeather, FRED, Polymarket

Additional to request from user:
- Sports data API (if ESPN is insufficient for live scoring)
- Any premium market data feeds

---

## Success metrics (by morning)

- [ ] System runs overnight without crash
- [ ] All active markets captured in `market_snapshots`
- [ ] At least 4 strategies active and generating signals
- [ ] Trades logged to Supabase with entry/exit/PNL
- [ ] Daily summary shows total P&L
- [ ] Strategies self-evaluate and adjust parameters
- [ ] Zero manual intervention required after launch