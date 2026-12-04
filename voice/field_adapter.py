# voice/field_adapter.py — каркас
import sqlite3

class FieldAdapter:
    """Duck-typed источник для search_branches/follow_up
    поверх conversations_layers_full.db. bridge.py не трогаем."""

    LAYER_ROLES = None  # заполним после разведки: {'word': ..., 'phrase': ..., 'sentence': ...}

    def __init__(self, db_path):
        self.conn = sqlite3.connect(db_path)
        self.conn.execute("PRAGMA cache_size=-200000")  # ~200 МБ кэша ОС
        roles = dict(self.conn.execute(
            "SELECT role, COUNT(*) FROM modes GROUP BY role"))
        print("Слои в БД:", roles)

    def landing(self, word):
        # десант: точный lookup по idx_modes_content
        return self.conn.execute(
            "SELECT hash, role, content FROM modes "
            "WHERE content = ? ORDER BY hash", (word,)).fetchall()

    def parents_of(self, h):
        return [r[0] for r in self.conn.execute(
            "SELECT parent_hash FROM mode_parents WHERE hash = ?", (h,))]

    def nodes(self, hashes):
        qs = ",".join("?" * len(hashes))
        return self.conn.execute(
            f"SELECT hash, role, content FROM modes WHERE hash IN ({qs})",
            hashes).fetchall()
