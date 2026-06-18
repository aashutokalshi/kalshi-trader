"""
Strategy cycle entrypoint — run every 15 minutes via cron.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.engine import run_cycle
from src.evaluate import evaluate_strategies
from src.db import get_supabase

print("=" * 60)
print("KALSHI TRADING ENGINE — STRATEGY CYCLE")
print("=" * 60)

# Run the main cycle
summary = run_cycle()

# Evaluate strategy performance
evaluate_strategies()

print(f"\n✅ Cycle done — signals: {summary['signals']}, "
      f"executed: {summary['executed']}, elapsed: {summary['elapsed_s']}s")