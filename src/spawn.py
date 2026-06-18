"""
Strategy spawner — creates new strategy instances for uncovered market segments.
Runs every 2 hours.
"""
import json
import random
from datetime import datetime
from .kalshi_client import KalshiClient
from .scanner import MarketScanner
from .db import get_supabase


MARKET_SEGMENTS = ["weather", "sports", "economy", "crypto", "politics", "entertainment"]

STRATEGY_TEMPLATES = {
    "weather": {
        "name": "weather_momentum",
        "description": "NWS forecast momentum → Kalshi price lag",
        "params": {
            "forecast_shift_threshold": round(random.uniform(0.10, 0.25), 2),
            "max_hold_minutes": random.choice([60, 90, 120, 180]),
            "entry_size_pct": 0.1,
        },
    },
    "sports": {
        "name": "sports_momentum",
        "description": "ESPN score change momentum",
        "params": {
            "score_change_threshold": random.choice([2, 3, 5, 7]),
            "max_hold_minutes": random.choice([15, 30, 45, 60]),
            "entry_size_pct": 0.1,
        },
    },
    "economy": {
        "name": "odds_arb",
        "description": "Cross-venue odds arbitrage",
        "params": {
            "min_edge_pct": round(random.uniform(0.03, 0.08), 2),
            "max_hold_minutes": random.choice([30, 60, 90]),
            "entry_size_pct": 0.1,
        },
    },
}


def spawn():
    supabase = get_supabase()
    scanner = MarketScanner()
    print(f"\n🚀 Strategy spawner | {datetime.now().strftime('%H:%M:%S')}")

    # Find active market segments
    df = scanner.get_all_tradeable()
    if df.empty:
        print("  No tradeable markets found")
        return

    active_segments = set(df["market_type"].dropna().unique())
    print(f"  Active segments: {active_segments}")

    # Find which segments already have active strategies
    active_strategies = supabase.table("strategies").select("name,status").eq("status", "active").execute()
    active_names = {s["name"] for s in active_strategies.data}

    # Get market counts per segment
    segment_counts = df.groupby("market_type").size().to_dict()

    spawned = 0
    for segment in active_segments:
        if segment not in STRATEGY_TEMPLATES:
            continue
        template = STRATEGY_TEMPLATES[segment]
        if template["name"] in active_names:
            continue  # already have an active strategy for this segment
        if segment_counts.get(segment, 0) < 2:
            continue  # need at least 2 markets to trade

        # Spawn new strategy
        params = json.dumps(template["params"])
        result = supabase.table("strategies").insert({
            "name": template["name"],
            "description": f"Auto-spawned: {template['description']}",
            "market_type": segment,
            "parameters": params,
            "status": "active",
        }).execute()
        if result.data:
            print(f"  ✅ Spawned {template['name']} for segment [{segment}] "
                  f"({segment_counts.get(segment, 0)} markets)")
            spawned += 1

    if spawned == 0:
        print("  ✅ All active segments covered")


if __name__ == "__main__":
    spawn()