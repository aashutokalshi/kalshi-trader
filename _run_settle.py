#!/usr/local/lib/hermes-agent/venv/bin/python3
import sys
import os

os.chdir('/root/.kalshi-trader')
sys.path.insert(0, '/root/.kalshi-trader')

from dotenv import load_dotenv
load_dotenv('/root/.env.kalshi')

from src.settle import settle

try:
    result = settle()
    print('SETTLEMENT DONE')
    print(result)
except Exception as e:
    print(f'SETTLEMENT ERROR: {e}')
    import traceback
    traceback.print_exc()