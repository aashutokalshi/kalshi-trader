import sys, time, traceback, os

os.chdir('/root/.kalshi-trader')
sys.path.insert(0, '.')

# Load env
env_path = os.path.expanduser('~/.env.kalshi')
if os.path.exists(env_path):
    with open(env_path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#'):
                k, _, v = line.partition('=')
                os.environ[k] = v

from src.engine import run_cycle
from src.evaluate import evaluate_strategies

start = time.time()
try:
    run_cycle()
    evaluate_strategies()
    elapsed = round(time.time() - start, 1)
    print(f'CYCLE DONE in {elapsed}s')
except Exception as e:
    elapsed = round(time.time() - start, 1)
    print(f'CYCLE ERROR after {elapsed}s: {e}')
    traceback.print_exc()