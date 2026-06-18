#!/usr/bin/env python3
"""Quick diagnostic: which part of the cycle is slow?"""
import sys, os, time
sys.path.insert(0, os.path.dirname(__file__))

import logging
log_date = time.strftime('%Y%m%d')
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s %(message)s',
    handlers=[
        logging.FileHandler(f'logs/cycle_{log_date}.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

try:
    logger.info('=== DIAG START ===')
    
    t0 = time.time()
    from src.engine import get_engine
    logger.info(f'Import engine: {time.time()-t0:.1f}s')
    
    t1 = time.time()
    engine = get_engine()
    logger.info(f'get_engine: {time.time()-t1:.1f}s')
    
    t2 = time.time()
    signals = []
    from src.strategies import run_all_strategies
    logger.info(f'Import strategies: {time.time()-t2:.1f}s')
    
    t3 = time.time()
    signals = run_all_strategies()
    logger.info(f'run_all_strategies returned {len(signals)} signals in {time.time()-t3:.1f}s')
    
    t4 = time.time()
    from src.evaluate import evaluate_strategies
    result = evaluate_strategies()
    logger.info(f'evaluate_strategies: {time.time()-t4:.1f}s')
    
    logger.info(f'=== DIAG DONE total={time.time()-t0:.1f}s ===')
    print(f'DIAG DONE: signals={len(signals)}, eval={result}, total={time.time()-t0:.1f}s')
except Exception as e:
    logger.error(f'DIAG ERROR: {e}', exc_info=True)
    print(f'ERROR: {e}')