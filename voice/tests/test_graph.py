# voice/tests/test_graph.py
"""Тесты Graph: add, build, resonance, search, утечки."""

from voice.graph import Graph
from voice.mode import Mode


def _make_graph():
    """Граф: a (noun), b (verb), c (adjective), ab (sentence).

    Content разные — иначе a и b получат одинаковый hash (content в hash).
    """
    g = Graph()
    a = g.add(Mode(hash="", parents=[], role="noun", content="a"))
    b = g.add(Mode(hash="", parents=[], role="verb", content="b"))
    c = g.add(Mode(hash="", parents=[], role="adjective", content="c"))
    ab = g.build([a, b], role="sentence", content="ab")
    return g, a, b, c, ab


def test_add_no_duplicate():
    """add: тот же hash — не перезаписывает, возвращает существующую."""
    g = Graph()
    m1 = Mode(hash="", parents=["a"], role="noun", content="first")
    m2 = Mode(hash=m1.hash, parents=["a"], role="noun", content="second")
    g.add(m1)
    result = g.add(m2)
    assert result is m1
    assert result.content == "first"  # не перезаписано


def test_build_deterministic():
    """build: те же дети + role → тот же hash."""
    g = Graph()
    a = g.add(Mode(hash="", parents=[], role="noun", content="a"))
    b = g.add(Mode(hash="", parents=[], role="verb", content="b"))
    ab1 = g.build([a, b], role="sentence", content="ab")
    ab2 = g.build([b, a], role="sentence", content="ab")  # порядок другой
    assert ab1.hash == ab2.hash
    assert ab1 is ab2  # уже в графе


def test_children_index():
    """children: по индексу, O(1)."""
    g, a, b, c, ab = _make_graph()
    children = g.children(a)
    assert ab.hash in children
    children.append("fake")
    assert "fake" not in g.children(a)


def test_children_no_duplicate():
    """children: без дубликатов (add дважды)."""
    g = Graph()
    a = g.add(Mode(hash="", parents=[], role="noun", content="a"))
    ab = g.build([a], role="sentence", content="ab")
    g.add(ab)
    assert g.children(a).count(ab.hash) == 1


def test_resonance_direct():
    """resonance: прямые связи (parents ∩ question)."""
    g, a, b, c, ab = _make_graph()
    assert g.resonance([a], ab) == 1
    assert g.resonance([a, b], ab) == 2


def test_resonance_exact():
    """resonance: точное совпадение → len(question) + 1."""
    g, a, b, c, ab = _make_graph()
    assert g.resonance([ab], ab) == 2
    assert g.resonance([a, ab], ab) == 3


def test_resonance_zero():
    """resonance: нет связей → 0."""
    g, a, b, c, ab = _make_graph()
    assert g.resonance([c], ab) == 0


def test_search_exact():
    """search: точное совпадение → exact=True."""
    g, a, b, c, ab = _make_graph()
    result, exact, score = g.search([ab])
    assert result.hash == ab.hash
    assert exact is True
    assert score == 2


def test_search_tie_break():
    """search: tie → hash (первый), exact=False.

    Вопрос — [x], где x не в графе, но в parents(ab1) и parents(ab2).
    """
    g = Graph()
    a = g.add(Mode(hash="", parents=[], role="noun", content="a"))
    b = g.add(Mode(hash="", parents=[], role="verb", content="b"))
    x = Mode(hash="", parents=[], role="router", content="x_not_in_graph")
    ab1 = g.add(Mode(hash="", parents=[a.hash, b.hash, x.hash], role="s1", content="ab1"))
    ab2 = g.add(Mode(hash="", parents=[a.hash, b.hash, x.hash], role="s2", content="ab2"))
    result, exact, score = g.search([x])
    assert exact is False
    assert result.hash == min(ab1.hash, ab2.hash)
    assert score == 1


def test_search_empty():
    """search: пустой граф → None."""
    g = Graph()
    result, exact, score = g.search([])
    assert result is None
    assert exact is False
    assert score == 0


def test_search_no_resonance():
    """search: нет резонанса → None (вопрос — мода не из графа)."""
    g = Graph()
    a = g.add(Mode(hash="", parents=[], role="noun", content="a"))
    b = g.add(Mode(hash="", parents=[], role="verb", content="b"))
    outsider = Mode(hash="", parents=[], role="adjective", content="c_not_in_graph")
    result, exact, score = g.search([outsider])
    assert result is None
    assert score == 0


def test_stats():
    """stats: без утечек (вычисляется)."""
    g, a, b, c, ab = _make_graph()
    s = g.stats()
    assert s["modes"] == 4
    assert s["edges"] >= 2