# voice/memory.py
"""
Memory — память из conversations (sqlite). Без семантики. Только структура.

Поиск по content (LIKE). Детерминизм.
Одно соединение на процесс (глобально). PRAGMA synchronous=NORMAL.
"""

from __future__ import annotations

import sqlite3
import threading
from typing import List, Optional, Tuple


DB_PATH = r"F:\conversations_layers_full.db"


_conn: Optional[sqlite3.Connection] = None
_conn_lock = threading.Lock()


def _get_conn() -> Optional[sqlite3.Connection]:
    """Один раз открыть соединение (глобально). Если нет — None."""
    global _conn
    if _conn is not None:
        return _conn
    try:
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.execute("PRAGMA synchronous=NORMAL")
        return _conn
    except Exception:
        return None


def search_memory(
    query: str,
    limit: int = 10,
) -> List[Tuple[str, str, str]]:
    """
    Поиск по content в памяти.

    Возвращает: список (hash, role, content).
    Если БД нет — пусто.
    """
    conn = _get_conn()
    if conn is None:
        return []

    with _conn_lock:
        cur = conn.cursor()
        cur.execute(
            "SELECT hash, role, content FROM modes WHERE content LIKE ? LIMIT ?",
            (f"%{query}%", limit)
        )
        return cur.fetchall()


def count_memory() -> int:
    """Сколько мод в памяти. 0 — если БД нет."""
    conn = _get_conn()
    if conn is None:
        return 0

    with _conn_lock:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM modes")
        return cur.fetchone()[0]