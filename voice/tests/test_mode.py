# voice/tests/test_mode.py
"""Тесты Mode: детерминизм, content, утечки."""

import time

from voice.mode import Mode, BASE_ROLES


def test_hash_deterministic_order():
    """Порядок родителей не важен: те же родители → тот же hash."""
    m1 = Mode(hash="", parents=["a", "b"], role="noun")
    m2 = Mode(hash="", parents=["b", "a"], role="noun")
    assert m1.hash == m2.hash


def test_hash_depends_on_role():
    """Role входит в hash: noun ≠ verb."""
    m1 = Mode(hash="", parents=["a"], role="noun")
    m2 = Mode(hash="", parents=["a"], role="verb")
    assert m1.hash != m2.hash


def test_hash_depends_on_content():
    """Content входит в hash: 'к' ≠ 'о' (разные буквы — разные моды)."""
    m1 = Mode(hash="", parents=[], role="letter", content="к")
    m2 = Mode(hash="", parents=[], role="letter", content="о")
    assert m1.hash != m2.hash
    # «ко» ≠ «от» (разные слоги — разные моды)
    ko = Mode(hash="", parents=["x", "y"], role="syllable", content="ко")
    ot = Mode(hash="", parents=["x", "y"], role="syllable", content="от")
    assert ko.hash != ot.hash


def test_hash_depends_on_parents():
    """Разные родители → разный hash."""
    m1 = Mode(hash="", parents=["a"], role="noun")
    m2 = Mode(hash="", parents=["b"], role="noun")
    assert m1.hash != m2.hash


def test_hash_length():
    """Hash — 32 hex символа (HASH_LEN)."""
    m = Mode(hash="", parents=["a"], role="noun")
    assert len(m.hash) == 32


def test_trace_id_property():
    """trace_id — property, не хранится."""
    m = Mode(hash="", parents=["a"], role="noun")
    tid = m.trace_id
    assert tid.startswith("noun_")
    assert len(tid) == len("noun_") + 16


def test_created_default():
    """created — default_factory=time.time (не 0.0)."""
    before = time.time()
    m = Mode(hash="", parents=[], role="noun")
    after = time.time()
    assert before <= m.created <= after


def test_parents_sorted_copy():
    """parents — сортированная копия (не ссылка)."""
    original = ["b", "a"]
    m = Mode(hash="", parents=original, role="noun")
    assert m.parents == ["a", "b"]
    original.append("c")
    assert m.parents == ["a", "b"]


def test_to_dict_copy():
    """to_dict — копия parents (не ссылка)."""
    m = Mode(hash="", parents=["a", "b"], role="noun", content="кот")
    d = m.to_dict()
    d["parents"].append("c")
    assert m.parents == ["a", "b"]


def test_from_dict_created_fallback():
    """from_dict: created=0.0 → time.time()."""
    before = time.time()
    m = Mode.from_dict({"hash": "x", "parents": [], "role": "noun", "created": 0.0})
    after = time.time()
    assert before <= m.created <= after


def test_from_dict_roundtrip():
    """Round-trip: to_dict → from_dict → to_dict."""
    m1 = Mode(hash="", parents=["a", "b"], role="noun", content="кот")
    d1 = m1.to_dict()
    m2 = Mode.from_dict(d1)
    d2 = m2.to_dict()
    assert d1 == d2


def test_base_roles():
    """BASE_ROLES — frozenset (не растёт)."""
    assert "noun" in BASE_ROLES
    assert "verb" in BASE_ROLES
    assert isinstance(BASE_ROLES, frozenset)