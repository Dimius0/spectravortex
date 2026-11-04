# voice/tests/test_search.py
"""Тесты search: сборка (graph + focus + extend + emission)."""

from voice.emission import Vortex
from voice.graph import Graph
from voice.mode import Mode
from voice.search import search, search_simple, search_with_focus


def _make_graph():
    """Граф: a (noun), b (verb), c (adjective), ab (sentence)."""
    g = Graph()
    a = g.add(Mode(hash="", parents=[], role="noun", content="a"))
    b = g.add(Mode(hash="", parents=[], role="verb", content="b"))
    c = g.add(Mode(hash="", parents=[], role="adjective", content="c"))
    ab = g.build([a, b], role="sentence", content="ab")
    return g, a, b, c, ab


def test_search_simple():
    """search_simple: только резонанс, без фокуса/акта."""
    g, a, b, c, ab = _make_graph()
    result, exact, score = search_simple([ab], g)
    assert result.hash == ab.hash
    assert exact is True


def test_search_empty_question():
    """search: пустой вопрос → None."""
    g, a, b, c, ab = _make_graph()
    result, exact, score = search([], g)
    assert result is None
    assert score == 0


def test_search_exact():
    """search: точный ответ."""
    g, a, b, c, ab = _make_graph()
    result, exact, score = search([ab], g, use_focus=False, use_emission=False)
    assert result.hash == ab.hash
    assert exact is True


def test_search_with_emission():
    """search: с актом (vortex)."""
    g, a, b, c, ab = _make_graph()
    v = Vortex()
    result, exact, score = search([ab], g, use_focus=False, use_emission=True, vortex=v)
    assert result.hash == ab.hash
    assert v.field_energy > 0


def test_search_with_focus():
    """search: с фокусом и фуркацией.

    Вопрос — [x] (x не в графе). ab1, ab2 — tie по резонансу.
    """
    g = Graph()
    a = g.add(Mode(hash="", parents=[], role="noun", content="a"))
    b = g.add(Mode(hash="", parents=[], role="verb", content="b"))
    x = Mode(hash="", parents=[], role="router", content="x_not_in_graph")
    ab1 = g.add(Mode(hash="", parents=[a.hash, b.hash, x.hash], role="s1", content="ab1"))
    ab2 = g.add(Mode(hash="", parents=[a.hash, b.hash, x.hash], role="s2", content="ab2"))
    result, exact, score = search_with_focus([x], g, focus_k=3)
    assert exact is False
    assert result is not None
    assert result.role == "extended"


def test_search_no_resonance():
    """search: нет резонанса → None."""
    g = Graph()
    a = g.add(Mode(hash="", parents=[], role="noun", content="a"))
    b = g.add(Mode(hash="", parents=[], role="verb", content="b"))
    outsider = Mode(hash="", parents=[], role="adjective", content="c_not_in_graph")
    result, exact, score = search([outsider], g)
    assert result is None
    assert score == 0


def test_search_graph_unchanged():
    """search: граф не меняется (extend не добавляет)."""
    g = Graph()
    a = g.add(Mode(hash="", parents=[], role="noun", content="a"))
    b = g.add(Mode(hash="", parents=[], role="verb", content="b"))
    ab1 = g.build([a, b], role="s1", content="ab1")
    ab2 = g.build([a, b], role="s2", content="ab2")
    size_before = len(g)
    search_with_focus([a], g)
    assert len(g) == size_before