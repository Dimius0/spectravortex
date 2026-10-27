# incremental_zmeyka.py
# 🐍 Потоковая змея: динамическая, детерминированная, за разумное время.
#
# Уровень: ВНУТРИ узла. Точки создаются и исчезают.
# Сеть (healer, heartbeat, peers) — отдельный уровень, не здесь.
#
# Гарантии:
# - Детерминизм: при однопоточной вставке/удалении порядок order()
#   зависит только от множества точек и порядка операций.
# - Сложность: add/remove — O(log n) амортизированно; order — O(n + n_rows).
# - Память: O(n) на точки + O(n) на index. Без дублирования y.
#
# Границы применимости:
# - n < 10K:   точный режим, мкс на операцию.
# - 10K–1M:    рабочий режим, мкс–мс на операцию.
# - 1M–10M:    граница RAM (4 GB), мс на операцию.
# - > 10M:     своп, время растёт ступенчато.
#
# Не гарантирует:
# - Параллельную безопасность (однопоточно).
# - Оптимальность dist/N (это не TSP, а порядок обхода для локальности).
# - Идентичность order() при разных порядках прихода точек.

import math
from bisect import bisect_left, insort
from typing import List, Tuple, Dict, Optional


class IncrementalZmeyka:
    """
    🐍 Потоковая змея для динамических точек.

    Точки создаются и исчезают. Каждая операция — локальна.
    Порядок обхода детерминирован при однопоточной работе.
    """

    __slots__ = (
        "n_rows", "rows", "y_edges", "index", "count",
        "_rebuild_every", "_adds_since_rebuild",
        "_deleted", "_compact_threshold",
        "_n_rebuild", "_n_compact", "_n_resize",
    )

    def __init__(
        self,
        n_rows_hint: int = 100,
        rebuild_every: int = 100,
        compact_threshold: int = 100,
    ):
        self.n_rows = max(1, int(n_rows_hint))
        self.rows: List[List[Tuple[float, float, int]]] = [
            [] for _ in range(self.n_rows)
        ]
        self.y_edges: List[float] = []
        # pid -> (x, y) | None (если удалён, но ещё не скомпакчен)
        self.index: Dict[int, Optional[Tuple[float, float]]] = {}
        self.count = 0                       # число ЖИВЫХ точек
        self._rebuild_every = max(1, int(rebuild_every))
        self._adds_since_rebuild = 0         # ТОЛЬКО вставки с последней перестройки
        self._deleted = 0                    # число удалённых, ещё не скомпакченных
        self._compact_threshold = max(1000, int(compact_threshold))
        self._n_rebuild = 0
        self._n_compact = 0
        self._n_resize = 0

    # ---------- Публичный API ----------

    def add(self, x: float, y: float, pid: int) -> bool:
        """Вставить точку. O(log n) + O(n/n_rows). False, если pid уже жив."""
        if pid in self.index:
            return False
        self.index[pid] = (x, y)
        if self.count == 0:
            self.rows[0].append((x, y, pid))
        else:
            r = self._find_row(y)
            insort(self.rows[r], (x, y, pid))
        self.count += 1
        self._adds_since_rebuild += 1
        # 1. Перестройка границ — пропорционально n, но не больше 10K.
        self._rebuild_every = max(100, min(50_000, self.count // 4))
        if self._adds_since_rebuild >= self._rebuild_every:
            self._rebuild_edges()
        # 2. Адаптивный n_rows — раз в 100 операций, не каждую
        if self.count % 100 == 0:
            self._maybe_resize()
        return True

    def remove(self, pid):
        if self.index.get(pid) is None:
            return False
        self.index[pid] = None
        self.count -= 1
        self._deleted += 1
        # Компакция — НЕ здесь. remove должен быть O(1) всегда.
        # Мёртвые записи не мешают order() (он проверяет idx.get(pid)).
        # Компакция — в _rebuild_edges (там уже O(n log n), заодно почистит).
        return True

    def contains(self, pid: int) -> bool:
        """Жив ли pid. O(1)."""
        return self.index.get(pid) is not None

    def order(self) -> List[int]:
        """Порядок обхода (только живые). O(n + n_rows)."""
        result: List[int] = []
        idx = self.index
        for r, row in enumerate(self.rows):
            if not row:
                continue
            if r % 2 == 0:
                for x, y, pid in row:
                    if idx.get(pid) is not None:
                        result.append(pid)
            else:
                for x, y, pid in reversed(row):
                    if idx.get(pid) is not None:
                        result.append(pid)
        return result

    def points_in_order(self):
        """Итератор по (x, y, pid) — только живые. Для кэш-локальности."""
        idx = self.index
        for r, row in enumerate(self.rows):
            if not row:
                continue
            it = row if r % 2 == 0 else reversed(row)
            for x, y, pid in it:
                if idx.get(pid) is not None:
                    yield x, y, pid

    def __len__(self) -> int:
        return self.count

    def stats(self) -> dict:
        return {
            "count": self.count,
            "deleted_pending": self._deleted,
            "n_rows": self.n_rows,
            "rows_used": sum(1 for r in self.rows if r),
            "adds_since_rebuild": self._adds_since_rebuild,
            "index_size": len(self.index),
            "n_rebuild": self._n_rebuild,
            "n_compact": self._n_compact,
            "n_resize": self._n_resize,
        }

    # ---------- Внутреннее ----------

    def _find_row(self, y: float) -> int:
        if not self.y_edges:
            return 0
        return bisect_left(self.y_edges, y)

    def _maybe_resize(self):
        """Адаптивный n_rows — ограничен sqrt(n) * 2."""
        target = max(1, int(math.sqrt(max(1, self.count))))
        if self.n_rows < target // 2:
            self._double_rows()
        elif self.n_rows > target * 2 and self.n_rows > 1:
            self._halve_rows()

    def _compact(self):
        """Удалить скомпакченные (pid=None) из rows. O(n)."""
        idx = self.index
        self._n_compact += 1
        new_rows: List[List[Tuple[float, float, int]]] = []
        for row in self.rows:
            if not row:
                new_rows.append(row)
                continue
            new_rows.append([p for p in row if idx.get(p[2]) is not None])
        # вычистить записи None из index
        dead = [pid for pid, v in idx.items() if v is None]
        for pid in dead:
            del idx[pid]
        self.rows = new_rows
        self._deleted = 0
        # после компакции — НЕ пересобираем границы.
        # y_edges пересоберутся по расписанию _rebuild_every в add.
        # Пустые строки не страшны: order() их пропускает, _find_row работает

    def _rebuild_edges(self):
        """Пересобрать y_edges и разложить точки по новым границам. O(n log n)."""
        self._adds_since_rebuild = 0
        self._n_rebuild += 1
        # собрать только живые
        # Компакция — здесь, где и так O(n log n).
        # Чистим мёртвых из index и rows, чтобы память не росла.
        if self._deleted > 0:
            idx = self.index
            dead = [pid for pid, v in idx.items() if v is None]
            for pid in dead:
                del idx[pid]
            # rows почистятся ниже — all_pts собирает только живых,
            # а self.rows перезапишется в конце.
            self._deleted = 0
        all_pts: List[Tuple[float, float, int]] = []
        idx = self.index
        for row in self.rows:
            for p in row:
                if idx.get(p[2]) is not None:
                    all_pts.append(p)
        n = len(all_pts)
        if n == 0:
            self.y_edges = []
            self.rows = [[] for _ in range(self.n_rows)]
            return
        if n == 1:
            self.y_edges = []
            self.rows = [[] for _ in range(self.n_rows)]
            self.rows[0] = all_pts
            return

        ys_sorted = sorted(p[1] for p in all_pts)
        self.y_edges = [
            ys_sorted[min(n - 1, (i * n) // self.n_rows)]
            for i in range(1, self.n_rows)
        ]
        new_rows: List[List[Tuple[float, float, int]]] = [
            [] for _ in range(self.n_rows)
        ]
        edges = self.y_edges
        for p in all_pts:
            r = bisect_left(edges, p[1]) if edges else 0
            new_rows[r].append(p)
        for row in new_rows:
            row.sort()                       # лексикографически: (x, y, pid)
        self.rows = new_rows

    def _double_rows(self):
        """Удвоить n_rows. Точки переразложатся в _rebuild_edges."""
        self._n_resize += 1
        self.n_rows *= 2
        self._rebuild_edges()

    def _halve_rows(self):
        """Уменьшить n_rows вдвое (не ниже 1)."""
        self._n_resize += 1
        new_n = max(1, self.n_rows // 2)
        if new_n == self.n_rows:
            return
        self.n_rows = new_n
        self._rebuild_edges()