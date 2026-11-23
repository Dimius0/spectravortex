# voice/logic.py
"""
Logic — вывод, проверка, достройка. Без семантики. Только структура.

Три операции:
    infer_for(question, graph)   — вывод из вопроса (через search + связку)
    validate(graph, conclusion, premises) — проверка: вывод следует из посылок?
    furkate(graph, landing)      — достройка ВВЕРХ (parents → sentence)

Принципы:
- Структура первична. Вывод = узел, у которого parents = посылки.
- Role вывода = "inference" (отличать от фактов: noun/phrase).
- validate: ⊆ → exact=True, ∩≠∅ → exact=False.
- add_to_graph=False — вывод временный (тень), граф не растёт.
- Без семантики, без резонанса, без эвристик.

Работает с графом из voice/builder.py:
Node(hash/role/content), graph.get/children/parents/add/link.
"""

from __future__ import annotations

from typing import List, Optional, Tuple

from voice.search import search as search_fn, _norm


# ----------------------------------------------------------------------
# Утилиты: родители узла в обеих формах
# ----------------------------------------------------------------------

def _parents_of(graph, node) -> list:
    """Список хешей родителей: у тени — атрибут, у узла — граф."""
    ps = getattr(node, "parents", None)
    if ps is not None:
        return list(ps)
    try:
        return list(graph.parents(node))
    except Exception:
        return []


class _Shadow:
    """Временный вывод без записи в граф: держит посылки при себе."""

    def __init__(self, premises, content: str):
        self.hash = None
        self.role = "inference"
        self.content = content
        self.parents = [_norm(p)[0] for p in premises]


def _link_inference(graph, premises, content: str):
    """Узел-вывод в графе; посылки становятся его родителями."""
    inf = graph.add("inference", content)
    for p in premises:
        pnode = graph.get(_norm(p)[0])
        if pnode is not None:      # кортежи из памяти пропускаем
            graph.link(pnode, inf)
    return inf


# ----------------------------------------------------------------------
# infer — вывод из вопроса
# ----------------------------------------------------------------------

def infer_for(
    question: str,
    graph,
    focus_k: int = 3,
    add_to_graph: bool = False,
) -> Tuple[Optional[object], bool]:
    """
    Вывод из вопроса.

    1. search(question, graph, exclude_roles=["inference"]) → посылки.
    2. Вывод = узел с role="inference" и parents=посылки.
       add_to_graph=True — записать в граф; False — тень (временно).

    Возвращает: (inference, exact).
    - exact = (len(answer) == 1) — как в search.
    - None, если search не нашёл.
    """
    answer, exact = search_fn(
        question, graph, focus_k=focus_k,
        exclude_roles=["inference"],   # не находим свои же выводы
    )
    if answer is None:
        return None, False

    premises = answer

    if add_to_graph:
        inference = _link_inference(graph, premises, question)
    else:
        inference = _Shadow(premises, question)

    return inference, exact


# ----------------------------------------------------------------------
# validate — проверка вывода
# ----------------------------------------------------------------------

def validate(
    graph,
    conclusion,
    premises: List,
) -> Tuple[bool, bool]:
    """
    Проверить, что conclusion следует из premises.

    - посылки ⊆ parents вывода  → (True, True)   — полное следование.
    - посылки ∩ parents ≠ ∅     → (True, False)  — частичное.
    - иначе                     → (False, False) — не следует.
    """
    if conclusion is None:
        return False, False

    premise_hashes = {_norm(p)[0] for p in premises}
    conclusion_parents = set(_parents_of(graph, conclusion))

    if premise_hashes and premise_hashes <= conclusion_parents:
        return True, True
    if premise_hashes & conclusion_parents:
        return True, False
    return False, False


def validate_chain(
    graph,
    chain: List,
) -> Tuple[bool, bool]:
    """
    Проверить цепочку A → B → C: каждый следующий узел держит предыдущего
    в parents. exact = True, если на каждом шаге parents предыдущего
    полностью покрыты parents следующего.
    """
    if len(chain) < 2:
        return False, False

    for i in range(1, len(chain)):
        prev, curr = chain[i - 1], chain[i]
        if _norm(prev)[0] not in _parents_of(graph, curr):
            return False, False

    for i in range(1, len(chain)):
        prev, curr = chain[i - 1], chain[i]
        if not (set(_parents_of(graph, prev)) <= set(_parents_of(graph, curr))):
            return True, False

    return True, True


# ----------------------------------------------------------------------
# furkate — достройка ВВЕРХ (parents → sentence)
# ----------------------------------------------------------------------

def furkate(
    graph,
    landing,
    max_depth: int = 3,
    max_results: int = 10,
) -> List:
    """
    Достроить от landing ВВЕРХ по parents до sentence. С потолком:
    сначала собираем предложения, фразы — только если предложения
    не набрались. Не добавляет в граф.
    """
    visited = {_norm(landing)[0]}
    frontier = [landing]
    sentences, phrases = [], []

    for _ in range(max_depth):
        next_frontier = []
        for m in frontier:
            for p_hash in _parents_of(graph, m):
                if p_hash in visited:
                    continue
                visited.add(p_hash)
                p = graph.get(p_hash)
                if p is None:
                    continue
                role = _norm(p)[1]
                if role == "inference":
                    continue
                if role == "sentence":
                    sentences.append(p)
                    if len(sentences) >= max_results:
                        return sentences
                else:
                    phrases.append(p)
                    next_frontier.append(p)
        frontier = next_frontier
        if not frontier:
            break

    # предложения первыми, добор фразами до потолка
    out = sentences + phrases
    return out[:max_results]


# ----------------------------------------------------------------------
# reason — цикл: infer → validate → furkate
# ----------------------------------------------------------------------

def reason(
    question: str,
    graph,
    focus_k: int = 3,
    add_to_graph: bool = False,
) -> dict:
    """
    Полный цикл логики: infer → validate → furkate.

    Возвращает dict:
    - inference: узел/тень | None — вывод.
    - exact: bool — вывод точный (одна landing).
    - premises: List — посылки (ответ search).
    - validated: bool — вывод следует из посылок.
    - validate_exact: bool — ⊇ (полное следование).
    - furkated: List — достройка вверх (phrase, sentence).
    - honest: bool — честный ответ (validated и furkated непусто).
    """
    # 1. Вывод
    inference, exact = infer_for(
        question, graph, focus_k=focus_k, add_to_graph=add_to_graph
    )
    if inference is None:
        return {'inference': None, 'exact': False, 'premises': [],
                'validated': False, 'validate_exact': False,
                'furkated': [], 'honest': False}

    # Посылки — то, из чего собран вывод
    premises = [graph.get(h) for h in _parents_of(graph, inference)]
    premises = [p for p in premises if p is not None]

    # 2. Проверка
    validated, validate_exact = validate(graph, inference, premises)

    # 3. Достройка от якоря (первая посылка)
    landing = premises[0] if premises else None
    furkated = furkate(graph, landing) if landing else []

    # 4. Честность: вывод следует И достройка непуста
    honest = validated and len(furkated) > 0

    return {'inference': inference, 'exact': exact,
            'premises': premises, 'validated': validated,
            'validate_exact': validate_exact, 'furkated': furkated,
            'honest': honest}


# ----------------------------------------------------------------------
# validate_linguistic — проверка TEES-обмена
# ----------------------------------------------------------------------

def validate_linguistic(word_a: str, word_b: str) -> bool:
    """
    Проверить: word_a и word_b — валидный TEES-обмен?
    Использует voice/linguistic.py (база обменов через хеши).
    """
    try:
        from voice.linguistic import validate_exchange
    except ModuleNotFoundError:
        return False
    return validate_exchange(word_a, word_b)


if __name__ == "__main__":
    from pathlib import Path
    from voice.builder import build_field

    text = Path("JOURNAL.md").read_text(encoding="utf-8", errors="ignore")
    graph = build_field(text)

    for q in ["вихрь", "TEES", "поле"]:
        r = reason(q, graph)
        print("=" * 50)
        print("Вопрос:", q, "| exact:", r["exact"],
              "| validated:", r["validated"],
              "| validate_exact:", r["validate_exact"],
              "| honest:", r["honest"])
        print("  посылок:", len(r["premises"]))
        for p in r["premises"][:4]:
            h, role, content = _norm(p)
            print(f"    [{role}] {content[:70]}")
        print("  достройка:", len(r["furkated"]))
        for f in r["furkated"][:4]:
            h, role, content = _norm(f)
            print(f"    [{role}] {content[:70]}")
