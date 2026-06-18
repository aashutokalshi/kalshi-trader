#!/usr/bin/env python3
import subprocess
import sys

# Install dependencies
subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', 'python-dotenv'], check=False)

# Now run the settlement
import os
os.chdir('/root/.kalshi-trader')

# Load env
from dotenv import load_dotenv
load_dotenv('/root/.env.kalshi')

import sys
sys.path.insert(0, '.')
from src.settle import settle

try:
    result = settle()
    print('SETTLEMENT DONE')
    print(result)
except Exception as e:
    print(f'SETTLEMENT ERROR: {e}')
    import traceback
    traceback.print_exc()