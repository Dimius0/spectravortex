# voice/graph.py
"""
Graph — граф мод. Длительная память.

Операции:
    add       — добавить моду (обновить индекс children)
    build     — собрать моду из детей (детерминированно)
    resonance — число прямых связей между вопросом и кандидатом (симметрично)
    search    — мода с максимальным резонансом (tie-break: hash)

Без утечек:
- индекс children — производное (можно пересобрать из parents)
- нет дубликатов в индексе (проверка при add)
- нет кэшей (resonance, search — вычисляются каждый раз)
- нет циклических ссылок (Mode не ссылается на Graph)
"""

from __future__ import annotations

from collections import defaultdict
from typing import Dict, List, Optional, Set, Tuple

from .mode import Mode


class Graph:
    """
    Граф мод.

    modes: hash → Mode
    _child_index: parent_hash → [child_hashes]  (производное, O(1) на children)
    """

    def __init__(self) -> None:
        self.modes: Dict[str, Mode] = {}
        self._child_index: Dict[str, List[str]] = defaultdict(list)

    # ------------------------------------------------------------------
    # Добавление
    # ------------------------------------------------------------------

    def add(self, mode: Mode) -> Mode:
        """Добавить моду. Обновить индекс children."""
        if mode.hash in self.modes:
            return self.modes[mode.hash]

        self.modes[mode.hash] = mode

        for p in mode.parents:
            child_list = self._child_index[p]
            if mode.hash not in child_list:
                child_list.append(mode.hash)

        return mode

    def get(self, hash: str) -> Optional[Mode]:
        """Получить моду по hash. O(1)."""
        return self.modes.get(hash)

    def children(self, mode: Mode) -> List[str]:
        """Дети моды (по индексу). O(1). Возвращает копию."""
        return list(self._child_index.get(mode.hash, []))

    # ------------------------------------------------------------------
    # Сборка
    # ------------------------------------------------------------------

    def build(
        self,
        children: List[Mode],
        role: str,
        content: str = "",
    ) -> Mode:
        """Собрать моду из детей. Порядок не важен (сортировка в Mode)."""
        child_hashes = [c.hash for c in children]
        mode = Mode(
            hash="",
            parents=child_hashes,
            role=role,
            content=content,
        )
        return self.add(mode)

    # ------------------------------------------------------------------
    # Резонанс (прямые связи, симметрично)
    # ------------------------------------------------------------------

    def resonance(self, question: List[Mode], candidate: Mode) -> int:
        """
        Резонанс = число прямых связей между вопросом и candidate.

        Точное совпадение → len(question) + 1.
        Иначе — сумма связей в обе стороны:
        - forward: candidate.parents ∩ question_hashes (снизу вверх)
        - backward: question.parents ∩ candidate_hashes (сверху вниз)
        Симметрично: TEES связывает в обе стороны.
        """
        q_hashes: Set[str] = {q.hash for q in question}

        if candidate.hash in q_hashes:
            return len(question) + 1

        # forward: candidate.parents ∩ question_hashes
        forward = len(set(candidate.parents) & q_hashes)

        # backward: для каждой q в question — q.parents ∩ candidate_hashes
        backward = 0
        for q in question:
            if candidate.hash in q.parents:
                backward += 1

        return forward + backward

    # ------------------------------------------------------------------
    # Поиск (максимальный резонанс)
    # ------------------------------------------------------------------

    def search(
        self, question: List[Mode]
    ) -> Tuple[Optional[Mode], bool, int]:
        """
        Поиск ответа: мода с максимальным резонансом.

        Возвращает: (mode, exact, score).
        - mode=None, если граф пуст или резонанс = 0.
        - exact=True, если максимум единственный.
        - score — резонанс (целое).

        Tie-break: hash (первый по сортировке).
        """
        if not self.modes:
            return None, False, 0

        scores: Dict[str, int] = {
            h: self.resonance(question, m)
            for h, m in self.modes.items()
        }

        max_score = max(scores.values())
        if max_score == 0:
            return None, False, 0

        candidates = sorted(h for h, s in scores.items() if s == max_score)

        best = self.modes[candidates[0]]
        exact = len(candidates) == 1
        return best, exact, max_score

    # ------------------------------------------------------------------
    # Утилиты
    # ------------------------------------------------------------------

    def __len__(self) -> int:
        return len(self.modes)

    def __contains__(self, hash: str) -> bool:
        return hash in self.modes

    def stats(self) -> dict:
        """Статистика (для отладки). Без утечек."""
        total_edges = sum(len(children) for children in self._child_index.values())
        return {
            "modes": len(self.modes),
            "index_keys": len(self._child_index),
            "edges": total_edges,
        }