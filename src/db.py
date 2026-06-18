"""Database utilities for Kalshi Trader."""
import psycopg2
from psycopg2 import pool
from supabase import create_client, Client
from .config import cfg

_postgres_pool: pool.SimpleConnectionPool = None
_supabase_client: Client = None


def get_postgres_pool() -> pool.SimpleConnectionPool:
    global _postgres_pool
    if _postgres_pool is None:
        _postgres_pool = psycopg2.pool.SimpleConnectionPool(
            1, 5,
            host=cfg.SUPABASE_DB_HOST,
            port=cfg.SUPABASE_DB_PORT,
            user=cfg.SUPABASE_DB_USER,
            password=cfg.SUPABASE_DB_PASSWORD,
            database=cfg.SUPABASE_DB_NAME,
        )
    return _postgres_pool


def get_supabase() -> Client:
    global _supabase_client
    if _supabase_client is None:
        _supabase_client = create_client(cfg.SUPABASE_URL, cfg.SUPABASE_SERVICE_KEY)
    return _supabase_client


def get_postgres_cursor():
    pool = get_postgres_pool()
    conn = pool.getconn()
    return conn, conn.cursor()