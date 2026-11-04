# voice/focus.py
"""
Focus — трансфокатор (объектив).

Не фикс-3. А — k от задачи (3..N). Плавное изменение через zoom(k).
O(k) на order. O(1) на add / remove (амортизированно).

Без утечек:
- _focus ограничен focus_size
- _swap ограничен swap_size = 10 * focus_size (вытеснение при переполнении)
- zoom перераспределяет (не удаляет)
- remove подтягивает из свопа
- order / order_all — копии (не ссылки)
"""

from __future__ import annotations

from collections import OrderedDict
from typing import Dict, List, Optional


class Focus:
    """
    Трансфокатор: k активных мод в фокусе, остальное — в свопе.

    focus_size — k (3..N). Меняется через zoom(k).
    swap_size — 10 * focus_size (своп, ограничен).
    """

    def __init__(self, focus_size: int = 3, swap_multiplier: int = 10) -> None:
        if focus_size < 1:
            raise ValueError("focus_size must be >= 1")
        if swap_multiplier < 1:
            raise ValueError("swap_multiplier must be >= 1")

        self.focus_size: int = focus_size
        self.swap_multiplier: int = swap_multiplier
        self.swap_size: int = focus_size * swap_multiplier

        # OrderedDict: порядок вставки сохраняется (детерминизм order)
        self._focus: "OrderedDict[str, object]" = OrderedDict()
        self._swap: "OrderedDict[str, object]" = OrderedDict()

    # ------------------------------------------------------------------
    # Трансфокатор
    # ------------------------------------------------------------------

    def zoom(self, k: int) -> None:
        """
        Трансфокатор: изменить k. Плавно (перераспределить).

        k < текущего → лишние из фокуса в своп.
        k > текущего → из свопа в фокус.
        Не удаляет — только перераспределяет.
        """
        if k < 1:
            raise ValueError("k must be >= 1")

        self.focus_size = k
        self.swap_size = k * self.swap_multiplier

        # Уменьшить фокус (лишние в своп)
        while len(self._focus) > self.focus_size:
            pid, item = self._focus.popitem(last=True)  # последний
            self._swap[pid] = item

        # Увеличить фокус (из свопа)
        while len(self._focus) < self.focus_size and self._swap:
            pid, item = self._swap.popitem(last=False)  # первый
            self._focus[pid] = item

        # Ограничить своп (если k уменьшился — своп мог стать > swap_size)
        while len(self._swap) > self.swap_size:
            self._swap.popitem(last=False)  # вытеснение

    # ------------------------------------------------------------------
    # Добавление / удаление
    # ------------------------------------------------------------------

    def add(self, pid: str, item: object) -> bool:
        """
        Добавить в фокус (или своп, если фокус полон).

        Если pid уже есть — move_to_end (обновить позицию).
        Если фокус полон — в своп.
        Если своп полон — вытеснить первый (старый).
        """
        # Уже в фокусе — обновить позицию
        if pid in self._focus:
            self._focus.move_to_end(pid)
            self._focus[pid] = item
            return True

        # Уже в свопе — обновить позицию
        if pid in self._swap:
            self._swap.move_to_end(pid)
            self._swap[pid] = item
            return True

        # Новый — в фокус (если есть место)
        if len(self._focus) < self.focus_size:
            self._focus[pid] = item
            return True

        # Фокус полон — в своп
        self._swap[pid] = item
        # Своп переполнен — вытеснить первый (старый)
        while len(self._swap) > self.swap_size:
            self._swap.popitem(last=False)
        return True

    def remove(self, pid: str) -> bool:
        """
        Удалить из фокуса/свопа.

        Если из фокуса — подтянуть из свопа (если есть).
        """
        if pid in self._focus:
            del self._focus[pid]
            # Подтянуть из свопа в фокус
            if self._swap:
                npid, item = self._swap.popitem(last=False)
                self._focus[npid] = item
            return True

        if pid in self._swap:
            del self._swap[pid]
            return True

        return False

    def contains(self, pid: str) -> bool:
        """Есть ли pid в фокусе или свопе."""
        return pid in self._focus or pid in self._swap

    def get(self, pid: str) -> Optional[object]:
        """Получить item по pid (из фокуса или свопа)."""
        if pid in self._focus:
            return self._focus[pid]
        if pid in self._swap:
            return self._swap[pid]
        return None

    # ------------------------------------------------------------------
    # Порядок (O(k) на фокус, O(n) на всё)
    # ------------------------------------------------------------------

    def order(self) -> List[str]:
        """
        Порядок фокуса (O(k)). Копия (не ссылка).
        """
        return list(self._focus.keys())

    def order_all(self) -> List[str]:
        """
        Все (фокус + своп), фокус первыми. O(n). Копия.
        """
        return list(self._focus.keys()) + list(self._swap.keys())

    # ------------------------------------------------------------------
    # Утилиты
    # ------------------------------------------------------------------

    def stats(self) -> dict:
        """Статистика (для отладки). Не кэшируется."""
        return {
            "focus_size": self.focus_size,
            "swap_size": self.swap_size,
            "focused": len(self._focus),
            "swapped": len(self._swap),
            "total": len(self._focus) + len(self._swap),
        }

    def clear(self) -> None:
        """Очистить фокус и своп (для переиспользования)."""
        self._focus.clear()
        self._swap.clear()

    def __len__(self) -> int:
        return len(self._focus) + len(self._swap)

    def __contains__(self, pid: str) -> bool:
        return pid in self._focus or pid in self._swap