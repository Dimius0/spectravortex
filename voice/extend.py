# voice/extend.py
"""
Extend — фуркация. Достроить детали (время, место) через связи.

Временно. Не сохраняется в длительной памяти (если не нужно).
Идём по связям base, активируем те, что ведут к focus, строим цепочку.

Без утечек:
- visited / frontier / path — ограничены max_depth
- extend НЕ добавляет в граф (возвращает моду, но не graph.add)
- answer_with_focus — без кэшей
- нет циклических ссылок (Mode не ссылается на Graph)
"""

from __future__ import annotations

from typing import List, Optional, Set, Tuple

from .graph import Graph
from .mode import Mode


def extend(
    base: Mode,
    focus: List[Mode],
    graph: Graph,
    max_depth: int = 3,
    add_to_graph: bool = False,
) -> Mode:
    """
    Достроить base через связи, ведущие к focus.

    Обёртка над extend_mode (для обратной совместимости).
    """
    return extend_mode(base, focus, graph, max_depth=max_depth)


def extend_mode(
    base: Mode,
    focus: List[Mode],
    graph: Graph,
    max_depth: int = 3,
) -> Mode:
    """
    Достроить base через связи, ведущие к focus. БЕЗ добавления в граф.

    Создаёт Mode напрямую (не через graph.build), чтобы не трогать граф.
    """
    if max_depth < 1:
        raise ValueError("max_depth must be >= 1")

    focus_hashes: Set[str] = {f.hash for f in focus}

    visited: Set[str] = {base.hash}
    frontier: List[str] = [base.hash]
    path: List[str] = []

    for _ in range(max_depth):
        next_frontier: List[str] = []
        for h in frontier:
            parent = graph.get(h)
            if parent is None:
                continue
            for child_hash in graph.children(parent):
                if child_hash in visited:
                    continue
                visited.add(child_hash)
                if child_hash in focus_hashes:
                    path.append(child_hash)
                next_frontier.append(child_hash)
        frontier = next_frontier
        if not frontier:
            break

    # Собираем хеши родителей: base + focus + path (без дубликатов)
    parent_hashes: List[str] = []
    seen: Set[str] = set()
    for h in [base.hash] + [f.hash for f in focus] + path:
        if h not in seen:
            seen.add(h)
            parent_hashes.append(h)

    # Создаём Mode напрямую (НЕ через graph.build)
    extended = Mode(
        hash="",
        parents=parent_hashes,
        role="extended",
        content=f"extended_{base.hash[:8]}",
    )
    # НЕ добавляем в граф (временно)
    return extended


def answer_with_focus(
    question: List[Mode],
    focus: List[Mode],
    graph: Graph,
    max_depth: int = 3,
) -> Tuple[Optional[Mode], bool, int]:
    """
    Ответ с фокусом: search, потом extend (если не exact).

    Возвращает: (mode, exact, score).
    """
    base, exact, score = graph.search(question)

    if base is None:
        return None, False, 0

    if exact:
        return base, True, score

    extended = extend_mode(base, focus, graph, max_depth=max_depth)
    return extended, False, score