# voice/search.py
"""
Search — честный десант: якорь в поле → ветви вверх по связям.
search()          — плоский список (обратная совместимость, для logic.py).
search_branches() — ветви: предложения якоря, сгруппированные по абзацам.
Семантику не решает — отдаёт структуру. Семантику делает модель.
"""

from __future__ import annotations

from typing import List, Optional, Tuple

# Приоритеты слоёв (импортируется в bridge)
_LAYER_PRIORITY = {
    "paragraph": 5, "section": 5, "document": 4,
    "sentence": 3, "phrase": 2, "noun": 1, "word": 1, "syllable": 1,
}

# Служебные слова: не ведут десант
_STOP = {
    "что", "как", "где", "когда", "почему", "зачем", "кто",
    "какой", "какая", "это", "и", "а", "но", "ли", "же",
    "такое", "так", "вот", "этот", "эта", "эти", "тот", "та", "те",
}


def _norm(m):
    """Mode/Node или кортеж → единая форма (hash, role, content)."""
    if isinstance(m, (tuple, list)):
        return str(m[0]), m[1], m[2]
    return m.hash, m.role, m.content


def _nodes_of(graph):
    return getattr(graph, "nodes", None) or graph.modes


def _parents_of(graph, node) -> list:
    fn = getattr(graph, "parents", None)
    if not callable(fn):
        return []
    try:
        hs = fn(node)
    except Exception:
        return []
    out = []
    for h in hs:
        n = graph.get(h) if isinstance(h, str) else h
        if n is not None:
            out.append(n)
    return out


def _find_by_content(graph, content: str) -> list:
    """Точное совпадение содержимого узла."""
    target = content.lower().strip()
    return [n for n in _nodes_of(graph).values()
            if n.content.lower() == target]


def _landings(graph, word: str) -> list:
    """Якорь слова: noun предпочтительнее, иначе любой ролью."""
    hits = _find_by_content(graph, word)
    if not hits:
        return []
    nouns = [h for h in hits if h.role in ("noun", "word")]
    return nouns or hits


def _ancestry(graph, node, max_up: int = 3) -> list:
    """Всё, что выше узла: фразы → предложения → абзацы (BFS по родителям)."""
    visited = {_norm(node)[0]}
    frontier = [node]
    ancestors = []
    for _ in range(max_up):
        nxt = []
        for m in frontier:
            for p in _parents_of(graph, m):
                h = _norm(p)[0]
                if h in visited:
                    continue
                visited.add(h)
                nxt.append(p)
                ancestors.append(p)
        frontier = nxt
    return ancestors


def _context_of(graph, sentence):
    """Абзац-контекст предложения (родитель ролью paragraph)."""
    for p in _parents_of(graph, sentence):
        if _norm(p)[1] == "paragraph":
            return p
    return None


def _overlap(node, words) -> int:
    """Сколько слов вопроса встречается в содержимом узла."""
    c = str(_norm(node)[2]).lower()
    return sum(1 for w in words if w in c)


def _memory_fallback(question: str, limit: int):
    try:
        from voice.memory import search_memory
        return search_memory(question, limit=limit) or None
    except Exception:
        return None


def search_branches(question, graph, max_branches=3, per_branch=3,
                    exclude_roles=None, max_up=3) -> list:
    """
    Ветви десанта: список dict(anchor, context, sentences, score).
    Ветвь = группа предложений одного абзаца. Поле подсказывает порядок
    (по совпадению контекста с вопросом), выбор остаётся за моделью.
    """
    words = [w for w in question.lower().split() if w]
    meaningful = [w for w in words if w not in _STOP]
    if meaningful:
        words = meaningful
    if not words:
        return []

    exclude = set(exclude_roles or [])

    landings_per_word = []
    for word in words:
        ls = _landings(graph, word)
        if exclude:
            ls = [m for m in ls if _norm(m)[1] not in exclude]
        if not ls:
            return []
        ls.sort(key=lambda m: _norm(m)[0])
        landings_per_word.append(ls)

    if len(words) == 1:
        anchor = landings_per_word[0][0]
        sentences = [a for a in _ancestry(graph, anchor, max_up=max_up)
                     if _norm(a)[1] == "sentence"]
    else:
        sentence_sets = []
        for ls in landings_per_word:
            s = set()
            for landing in ls:
                for a in _ancestry(graph, landing, max_up=max_up):
                    if _norm(a)[1] == "sentence":
                        s.add(_norm(a)[0])
            sentence_sets.append(s)
        common = set.intersection(*sentence_sets) if sentence_sets else set()
        if not common:
            return []
        anchor = landings_per_word[0][0]
        sentences = [graph.get(h) for h in sorted(common)
                     if graph.get(h) is not None]

    if not sentences:
        return [{"anchor": anchor, "context": None,
                 "sentences": [], "score": 0}]

    # ветви = группы предложений по абзацу-контексту
    groups = {}
    for s in sentences:
        ctx = _context_of(graph, s)
        key = _norm(ctx)[0] if ctx is not None else "-"
        groups.setdefault(key, {"context": ctx, "sentences": []})
        groups[key]["sentences"].append(s)

    branches = []
    for g in groups.values():
        g["sentences"].sort(key=lambda s: (-_overlap(s, words), _norm(s)[0]))
        score = _overlap(g["context"], words) if g["context"] is not None else 0
        branches.append({"anchor": anchor, "context": g["context"],
                         "sentences": g["sentences"], "score": score})
    branches.sort(key=lambda b: (-b["score"],
                                 _norm(b["context"])[0] if b["context"] else ""))
    for b in branches:
        b["sentences"] = b["sentences"][:per_branch]
    return branches[:max_branches]


def search(question, graph, focus_k=3, exclude_roles=None):
    """Плоский поиск для logic.py: якорь + предложения первой ветви."""
    branches = search_branches(question, graph, max_branches=1,
                               per_branch=focus_k, exclude_roles=exclude_roles)
    if not branches:
        mem = _memory_fallback(question, focus_k)
        if mem:
            return mem, False
        return None, False
    b = branches[0]
    answer = [b["anchor"]] + b["sentences"]
    return answer, len(answer) == 1


# ----------------------------------------------------------------------
# search_with_memory — граф + память (fallback)
# ----------------------------------------------------------------------

def search_with_memory(question, graph, focus_k=3, use_memory=True):
    """(results, exact, source): source = graph | memory | none."""
    answer, exact = search(question, graph, focus_k=focus_k)
    if answer is not None:
        return answer, exact, "graph"
    if use_memory:
        mem = _memory_fallback(question, focus_k)
        if mem:
            return mem, False, "memory"
    return None, False, "none"
