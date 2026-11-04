# voice/tests/test_extend.py
"""Тесты extend: фуркация, без добавления в граф, утечки."""

from voice.extend import extend, extend_mode, answer_with_focus
from voice.graph import Graph
from voice.mode import Mode


def _make_graph():
    """Граф: a (noun), b (verb), ab (sentence), abc (sentence)."""
    g = Graph()
    a = g.add(Mode(hash="", parents=[], role="noun", content="a"))
    b = g.add(Mode(hash="", parents=[], role="verb", content="b"))
    ab = g.build([a, b], role="sentence", content="ab")
    abc = g.build([ab], role="sentence", content="abc")
    return g, a, b, ab, abc


def test_extend_mode_not_in_graph():
    """extend_mode: не добавляет в граф."""
    g, a, b, ab, abc = _make_graph()
    size_before = len(g)
    extended = extend_mode(ab, [abc], g)
    assert extended.role == "extended"
    assert len(g) == size_before


def test_extend_mode_has_parents():
    """extend_mode: родители — base + focus + path."""
    g, a, b, ab, abc = _make_graph()
    extended = extend_mode(ab, [abc], g)
    assert ab.hash in extended.parents
    assert abc.hash in extended.parents


def test_extend_mode_deterministic():
    """extend_mode: те же входы → тот же hash."""
    g, a, b, ab, abc = _make_graph()
    e1 = extend_mode(ab, [abc], g)
    e2 = extend_mode(ab, [abc], g)
    assert e1.hash == e2.hash


def test_extend_mode_no_duplicates():
    """extend_mode: без дубликатов в parents."""
    g, a, b, ab, abc = _make_graph()
    extended = extend_mode(ab, [ab, abc], g)
    assert extended.parents.count(ab.hash) == 1


def test_extend_alias():
    """extend — обёртка над extend_mode."""
    g, a, b, ab, abc = _make_graph()
    e1 = extend(ab, [abc], g)
    e2 = extend_mode(ab, [abc], g)
    assert e1.hash == e2.hash


def test_answer_with_focus_exact():
    """answer_with_focus: exact → возвращает base."""
    g, a, b, ab, abc = _make_graph()
    result, exact, score = answer_with_focus([ab], [abc], g)
    assert result.hash == ab.hash
    assert exact is True


def test_answer_with_focus_not_exact():
    """answer_with_focus: не exact → extend."""
    g = Graph()
    a = g.add(Mode(hash="", parents=[], role="noun", content="a"))
    b = g.add(Mode(hash="", parents=[], role="verb", content="b"))
    x = Mode(hash="", parents=[], role="router", content="x_not_in_graph")
    ab1 = g.add(Mode(hash="", parents=[a.hash, b.hash, x.hash], role="s1", content="ab1"))
    ab2 = g.add(Mode(hash="", parents=[a.hash, b.hash, x.hash], role="s2", content="ab2"))
    result, exact, score = answer_with_focus([x], [ab2], g)
    assert exact is False
    assert result.role == "extended"


def test_answer_with_focus_no_base():
    """answer_with_focus: base=None → None."""
    g = Graph()
    result, exact, score = answer_with_focus([], [], g)
    assert result is None
    assert score == 0