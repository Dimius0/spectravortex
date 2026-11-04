# voice/search.py
"""
Search — поиск как детерминированное проявление.

Собирает: graph (резонанс) + focus (трансфокатор) + extend (фуркация) + emission (акт).

Без утечек:
- focus ограничен (фокус + своп)
- focus_modes ограничен k
- extend_mode не добавляет в граф
- emit не кэширует
- Vortex.field_energy ограничен max_energy
- нет циклических ссылок
"""

from __future__ import annotations

from typing import List, Optional, Tuple

from .emission import Vortex, emit
from .extend import extend_mode
from .focus import Focus
from .graph import Graph
from .mode import Mode


def search(
    question: List[Mode],
    graph: Graph,
    focus_k: int = 3,
    use_focus: bool = False,
    use_emission: bool = True,
    max_depth: int = 3,
    vortex: Optional[Vortex] = None,
) -> Tuple[Optional[Mode], bool, int]:
    """
    Поиск ответа.

    1. Если use_focus — сузить через Focus (трансфокатор).
    2. graph.search — резонанс (tie-break: hash).
    3. Если не exact и use_focus — extend_mode (фуркация) через focus.
    4. Если use_emission — emit (акт).

    Возвращает: (mode, exact, score).
    - mode=None, если граф пуст или резонанс = 0.
    - exact=True, если максимум единственный.
    - score — резонанс (целое).

    Параметры:
        question — список мод (вопрос)
        graph — граф (длительная память)
        focus_k — k для трансфокатора (если use_focus)
        use_focus — использовать ли трансфокатор
        use_emission — использовать ли акт (vortex)
        max_depth — глубина фуркации (extend)
        vortex — вихрь (если None — создать новый)
    """
    if not question:
        return None, False, 0

    # 1. Фокус (если нужен)
    focus_modes: List[Mode] = []
    if use_focus:
        focus = Focus(focus_size=focus_k)
        # Добавляем все моды графа в фокус (трансфокатор сузит)
        for m in graph.modes.values():
            focus.add(m.hash, m)
        # Берём только фокус (не своп) — O(k)
        focused_hashes = focus.order()
        focus_modes = [
            graph.get(h) for h in focused_hashes if graph.get(h) is not None
        ]

    # 2. Поиск (резонанс)
    base, exact, score = graph.search(question)

    # 3. Extend (если не exact и есть focus)
    if not exact and focus_modes and base is not None:
        extended = extend_mode(
            base, focus_modes, graph, max_depth=max_depth
        )
        # extended — новая мода (не в графе). Возвращаем её.
        # exact = False (не точный ответ, а достроенный)
        if use_emission:
            emit(extended, vortex=vortex, intensity=float(score))
        return extended, False, score

    # 4. Emission (акт) для точного ответа
    if use_emission and base is not None:
        emit(base, vortex=vortex, intensity=float(score))

    return base, exact, score


def search_simple(
    question: List[Mode],
    graph: Graph,
) -> Tuple[Optional[Mode], bool, int]:
    """
    Упрощённый поиск: без фокуса, без акта.

    Только резонанс + tie-break (hash).
    """
    return graph.search(question)


def search_with_focus(
    question: List[Mode],
    graph: Graph,
    focus_k: int = 3,
    max_depth: int = 3,
    vortex: Optional[Vortex] = None,
) -> Tuple[Optional[Mode], bool, int]:
    """
    Поиск с фокусом и фуркацией (без явного вызова search).

    Удобная обёртка: use_focus=True, use_emission=True.
    """
    return search(
        question=question,
        graph=graph,
        focus_k=focus_k,
        use_focus=True,
        use_emission=True,
        max_depth=max_depth,
        vortex=vortex,
    )