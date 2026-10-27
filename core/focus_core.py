# core/focus_core.py
# 🎯 FocusCore — ядро с фокусом-3 + своп.
#
# Одно ядро = 3 активных точки в фокусе, остальные — в свопе.
# O(3) на order, O(1) на add/remove (амортизированно).
#
# Не путать с IncrementalZmeyka:
# - IncrementalZmeyka — полный обход, O(n), для батча/отладки.
# - FocusCore — фокус-3 + своп, O(3), для потока реального времени.

from collections import deque
from typing import List, Set, Optional, Tuple


class FocusCore:
    """
    🎯 Одно ядро: 3 активных точки + своп.
    
    Рабочая память ограничена (как у человека: 3 факта срочно).
    Остальное — в свопе (буфер ожидания), не потеряно.
    """
    
    __slots__ = (
        "core_id", "focus_size", "swap_size",
        "_focused", "_swap", "_index",
    )
    
    def __init__(self, core_id: int, focus_size: int = 3, swap_size: int = 30):
        self.core_id = core_id
        self.focus_size = max(1, int(focus_size))
        self.swap_size = max(self.focus_size, int(swap_size))
        self._focused: deque = deque(maxlen=self.focus_size)
        self._swap: deque = deque(maxlen=self.swap_size)
        self._index: dict = {}  # pid -> (x, y) | None
    
    def add(self, x: float, y: float, pid: int) -> bool:
        """Добавить точку. В фокус (если место) или своп. O(1)."""
        if pid in self._index:
            return False
        self._index[pid] = (x, y)
        if len(self._focused) < self.focus_size:
            self._focused.append(pid)
        else:
            self._swap.append(pid)
        return True
    
    def remove(self, pid: int) -> bool:
        """Удалить. Из фокуса/свопа, своп → фокус. O(k), k=3."""
        if self._index.get(pid) is None:
            return False
        self._index[pid] = None
        try:
            self._focused.remove(pid)
        except ValueError:
            try:
                self._swap.remove(pid)
            except ValueError:
                pass
        # Своп → фокус (если есть место)
        if len(self._focused) < self.focus_size and self._swap:
            self._focused.append(self._swap.popleft())
        return True
    
    def contains(self, pid: int) -> bool:
        """Жив ли pid. O(1)."""
        return self._index.get(pid) is not None
    
    def order(self) -> List[int]:
        """Порядок обхода — только фокус. O(3)."""
        return [pid for pid in self._focused if self._index.get(pid) is not None]
    
    def order_all(self) -> List[int]:
        """Полный обход — фокус + своп + вне (только живые). O(n)."""
        result = []
        for pid in self._focused:
            if self._index.get(pid) is not None:
                result.append(pid)
        for pid in self._swap:
            if self._index.get(pid) is not None:
                result.append(pid)
        # Вне фокуса/свопа — тоже живые, но не в буфере
        for pid, v in self._index.items():
            if v is not None and pid not in self._focused and pid not in self._swap:
                result.append(pid)
        return result
    
    def reset(self):
        """Сбросить состояние (для переиспользования между задачами)."""
        self._focused.clear()
        self._swap.clear()
        self._index.clear()
    
    def stats(self) -> dict:
        return {
            'core_id': self.core_id,
            'focused': len(self._focused),
            'swap': len(self._swap),
            'total': sum(1 for v in self._index.values() if v is not None),
            'focus_size': self.focus_size,
            'swap_size': self.swap_size,
        }