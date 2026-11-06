# voice/logic.py
"""
Logic — вывод, проверка, достройка. Без семантики. Только структура.

Три операции:
    infer_for(question, graph)   — вывод из вопроса (через search + build)
    validate(graph, conclusion, premises) — проверка: вывод следует из посылок?
    furkate(graph, landing)      — достройка вверх (children → sentence), временно

Принципы:
- Структура первична. Вывод = мода с parents = посылки.
- Role вывода = "inference" (отличать от фактов: noun/verb).
- validate: ⊆ → exact=True, ∩≠∅ → exact=False.
- infer_for добавляет в граф (add_to_graph=True по умолчанию).
- furkate не добавляет (extend_mode, временно).
- Без семантики, без резонанса, без эвристик.
"""

from __future__ import annotations

from typing import List, Optional, Tuple

from voice.graph import Graph
from voice.mode import Mode
from voice.search import search as search_fn
from voice.extend import extend_mode


# ----------------------------------------------------------------------
# infer — вывод из вопроса
# ----------------------------------------------------------------------

def infer_for(
    question: str,
    graph: Graph,
    focus_k: int = 3,
    add_to_graph: bool = False,  # ← по умолчанию False
) -> Tuple[Optional[Mode], bool]:
    """
    Вывод из вопроса.

    1. search(question, graph, exclude_roles=["inference"]) → landing + фокус.
    2. graph.build(children=посылки, role="inference", content=question).
    3. Если add_to_graph — добавить в граф; иначе — extend_mode (временно).

    Возвращает: (inference_mode, exact).
    - exact = (len(answer) == 1) — как в search.
    - None, если search не нашёл.
    """
    answer, exact = search_fn(
        question, graph, focus_k=focus_k,
        exclude_roles=["inference"],  # ← не находим свои же выводы
    )
    if answer is None:
        return None, False

    # Посылки = landing + фокус (все моды из ответа search)
    premises = answer

    if add_to_graph:
        inference = graph.build(
            children=premises,
            role="inference",
            content=question,
        )
    else:
        inference = extend_mode(
            base=premises[0],
            focus=premises[1:],
            graph=graph,
            max_depth=3,
        )

    return inference, exact

def validate(
    graph: Graph,
    conclusion: Mode,
    premises: List[Mode],
) -> Tuple[bool, bool]:
    """
    Проверить, что conclusion следует из premises.

    - conclusion.parents ⊇ premises.hashes → exact=True.
    - conclusion.parents ∩ premises.hashes ≠ ∅ → exact=False.
    - Иначе → (False, False) — не следует.

    Возвращает: (follows, exact).
    """
    premise_hashes = {p.hash for p in premises}
    conclusion_parents = set(conclusion.parents)

    if premise_hashes <= conclusion_parents:
        return True, True

    if premise_hashes & conclusion_parents:
        return True, False

    return False, False

# ----------------------------------------------------------------------
# validate — проверка вывода
# ----------------------------------------------------------------------

def validate_chain(
    graph: Graph,
    chain: List[Mode],
) -> Tuple[bool, bool]:
    """
    Проверить цепочку A → B → C.
    chain[0] → chain[1] → ... → chain[-1].

    Возвращает: (valid, exact).
    - valid = True, если каждая следующая мода имеет предыдущую в parents.
    - exact = True, если цепочка полная (⊇ на каждом шаге).
    - False, False — если цепочка короче 2 или разрыв.
    """
    if len(chain) < 2:
        return False, False

    # 1. Проверка: каждая следующая мода имеет предыдущую в parents
    for i in range(1, len(chain)):
        prev = chain[i - 1]
        curr = chain[i]
        if prev.hash not in curr.parents:
            return False, False

    # 2. Проверка полноты: prev.parents ⊆ curr.parents на каждом шаге
    for i in range(1, len(chain)):
        prev = chain[i - 1]
        curr = chain[i]
        if not (set(prev.parents) <= set(curr.parents)):
            return True, False

    return True, True


# ----------------------------------------------------------------------
# furkate — достройка вверх (children → sentence)
# ----------------------------------------------------------------------

def furkate(
    graph: Graph,
    landing: Mode,
    max_depth: int = 3,
) -> List[Mode]:
    """
    Достроить от landing вверх по children до первого sentence (или max_depth).
    Не добавляет в граф. Возвращает список related (BFS-порядок).
    Стоп: нашли sentence на depth или frontier пуст.
    Фильтр: role != "inference" — достройка по тексту, не по выводам.
    """
    visited = {landing.hash}
    frontier = [landing.hash]
    related: List[Mode] = []

    for _ in range(max_depth):
        next_frontier = []
        found_sentence = False
        for h in frontier:
            m = graph.get(h)
            if m is None:
                continue
            for c_hash in graph.children(m):
                if c_hash in visited:
                    continue
                visited.add(c_hash)
                next_frontier.append(c_hash)
                c = graph.get(c_hash)
                if c is None:
                    continue
                if c.role == "inference":  # ← фильтр
                    continue
                related.append(c)
                if c.role == "sentence":
                    found_sentence = True
        frontier = next_frontier
        if found_sentence or not frontier:
            break

    return related

# ----------------------------------------------------------------------
# reason — цикл: infer → validate → furkate
# ----------------------------------------------------------------------

def reason(
    question: str,
    graph: Graph,
    focus_k: int = 3,
    add_to_graph: bool = False,
) -> dict:
    """
    Полный цикл логики: infer → validate → furkate.

    1. infer_for(question) — вывод (гипотеза).
    2. validate(graph, inference, premises) — следует ли из посылок.
    3. furkate(graph, landing) — достройка до sentence (по тексту).

    Возвращает dict:
    - inference: Mode | None — вывод.
    - exact: bool — вывод точный (одна landing).
    - premises: List[Mode] — посылки (landing + фокус).
    - validated: bool — вывод следует из посылок.
    - validate_exact: bool — ⊇ (полное следование).
    - furkated: List[Mode] — достройка (phrase, sentence).
    - honest: bool — честный ответ (validated и furkated непусто).
    """
    # 1. Вывод
    inference, exact = infer_for(
        question, graph, focus_k=focus_k, add_to_graph=add_to_graph
    )
    if inference is None:
        return {
            'inference': None,
            'exact': False,
            'premises': [],
            'validated': False,
            'validate_exact': False,
            'furkated': [],
            'honest': False,
        }

    # Посылки = parents вывода (то, из чего собран)
    premises = [graph.get(h) for h in inference.parents if graph.get(h)]

    # 2. Проверка
    validated, validate_exact = validate(graph, inference, premises)

    # 3. Достройка от landing (первая посылка)
    landing = premises[0] if premises else None
    furkated = furkate(graph, landing) if landing else []

    # 4. Честность: вывод следует И достройка непуста
    honest = validated and len(furkated) > 0

    return {
        'inference': inference,
        'exact': exact,
        'premises': premises,
        'validated': validated,
        'validate_exact': validate_exact,
        'furkated': furkated,
        'honest': honest,
    }    

# ----------------------------------------------------------------------
# validate_linguistic — проверка TEES-обмена
# ----------------------------------------------------------------------

def validate_linguistic(
    word_a: str,
    word_b: str,
) -> bool:
    """
    Проверить: word_a и word_b — валидный TEES-обмен?
    Использует voice/linguistic.py (база обменов через хеши).

    Возвращает: True, если обмен найден, иначе False.
    """
    from voice.linguistic import validate_exchange
    return validate_exchange(word_a, word_b)    