# voice/memory.py
"""
Memory — память из conversations (sqlite). Без семантики. Только структура.

Поиск по content (LIKE). Детерминизм.
"""

from __future__ import annotations

import sqlite3
from typing import List, Optional, Tuple


DB_PATH = r"F:\conversations_field.db"


def _connect() -> Optional[sqlite3.Connection]:
    """Подключиться к БД. Если нет — None."""
    try:
        return sqlite3.connect(DB_PATH)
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
    conn = _connect()
    if conn is None:
        return []

    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT hash, role, content FROM modes WHERE content LIKE ? LIMIT ?",
            (f"%{query}%", limit)
        )
        return cur.fetchall()
    finally:
        conn.close()


def count_memory() -> int:
    """Сколько мод в памяти. 0 — если БД нет."""
    conn = _connect()
    if conn is None:
        return 0

    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM modes")
        return cur.fetchone()[0]
    finally:
        conn.close()