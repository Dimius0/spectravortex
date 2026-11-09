# voice/search.py
"""
Search — честный ответ через решалки.

Схема:
1. grover-поиск по content — точка высадки (O(N)).
2. Много слов → пересечение related (общие ветки).
3. Расширение: sentence > phrase > word — до focus_k кандидатов нужного слоя.
4. Неоднозначность: если content встречается с разными role — все landing (уточни).
5. exact = (len(answer) == 1) — честно.
"""

from __future__ import annotations

from typing import List, Optional, Tuple

from voice.graph import Graph
from voice.mode import Mode


_LAYER_PRIORITY = {"sentence": 3, "phrase": 2, "word": 1}


def _find_by_content(graph: Graph, content: str) -> List[Mode]:
    content_lower = content.lower()
    return [m for m in graph.modes.values() if m.content.lower() == content_lower]


def _related_set(graph: Graph, landing: Mode, focus_k: int) -> set:
    """Множество hash related (BFS вверх), пока не наберём focus_k или кончатся связи."""
    visited = {landing.hash}
    frontier = [landing.hash]
    related_hashes: set = set()
    while frontier and len(related_hashes) < focus_k:
        next_frontier = []
        for h in frontier:
            m = graph.get(h)
            if m is None:
                continue
            for c_hash in graph.children(m):
                if c_hash not in visited:
                    visited.add(c_hash)
                    related_hashes.add(c_hash)
                    next_frontier.append(c_hash)
        frontier = next_frontier
    return related_hashes


def _pick_focus(
    graph: Graph,
    landing: Mode,
    common: set,
    focus_k: int,
) -> List[Mode]:
    """
    Фокус: до focus_k кандидатов из максимального слоя (sentence > phrase > word).

    Один BFS вверх. На каждом depth:
    - новые related (не visited), фильтр по common;
    - если слой кандидата выше текущего best_priority — сброс best;
    - если равен — добавляем.
    Стоп: len(best) >= focus_k или frontier пуст.
    """
    visited = {landing.hash}
    frontier = [landing.hash]

    best_priority = 0
    best: List[Mode] = []

    while frontier and len(best) < focus_k:
        next_frontier = []
        for h in frontier:
            m = graph.get(h)
            if m is None:
                continue
            for c_hash in graph.children(m):
                if c_hash in visited:
                    continue
                visited.add(c_hash)
                next_frontier.append(c_hash)

                if c_hash not in common:
                    continue
                c = graph.get(c_hash)
                if c is None:
                    continue

                p = _LAYER_PRIORITY.get(c.role, 0)
                if p > best_priority:
                    best_priority = p
                    best = [c]
                elif p == best_priority and p > 0:
                    best.append(c)
        frontier = next_frontier

    return best[:focus_k]


def search(
    question: str,
    graph: Graph,
    focus_k: int = 3,
    exclude_roles: Optional[List[str]] = None,
) -> Tuple[Optional[List[Mode]], bool]:
    words = [w for w in question.lower().split() if w]
    if not words:
        return None, False

    exclude = set(exclude_roles or [])

    # 1. Landing для каждого слова
    all_landings: List[List[Mode]] = []
    for word in words:
        landings = _find_by_content(graph, word)
        if exclude:
            landings = [m for m in landings if m.role not in exclude]
        if not landings:
            return None, False
        landings.sort(key=lambda m: m.hash)
        all_landings.append(landings)

    # 2. Неоднозначность: одно слово, но разные role → все landing (уточни)
    if len(words) == 1:
        roles = {m.role for m in all_landings[0]}
        if len(roles) > 1:
            return all_landings[0], False

    # 3. Related-множества (пересечение для многословных)
    related_sets = [
        _related_set(graph, landings[0], focus_k)
        for landings in all_landings
    ]

    common = set.intersection(*related_sets) if related_sets else set()
    if not common:
        # Fallback — память (conversations)
        from voice.memory import search_memory
        mem_results = search_memory(question, limit=focus_k)
        if mem_results:
            # Возвращаем как «моды» (псевдо)
            return mem_results, False
        return None, False

    # 4. Первый landing + фокус
    first_landing = all_landings[0][0]
    focus = _pick_focus(graph, first_landing, common, focus_k)

    answer = [first_landing] + focus
    exact = len(answer) == 1
    return answer, exact

# ----------------------------------------------------------------------
# search_with_memory — граф + память (fallback)
# ----------------------------------------------------------------------

def search_with_memory(
    question: str,
    graph: Graph,
    focus_k: int = 3,
    use_memory: bool = True,
) -> Tuple[Optional[List], bool, str]:
    """
    Поиск с памятью: сначала граф, потом память (если граф пуст).

    Возвращает: (results, exact, source).
    - source = "graph" — из графа (Mode).
    - source = "memory" — из памяти (кортежи hash, role, content).
    - source = "none" — ничего.
    """
    # 1. Граф
    answer, exact = search(question, graph, focus_k=focus_k)
    if answer is not None:
        return answer, exact, "graph"

    # 2. Память (fallback)
    if use_memory:
        from voice.memory import search_memory
        mem_results = search_memory(question, limit=focus_k)
        if mem_results:
            return mem_results, False, "memory"

    return None, False, "none"    