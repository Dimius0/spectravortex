# voice/tests/test_focus.py
"""Тесты Focus: трансфокатор, своп, утечки."""

from voice.focus import Focus


def test_focus_init():
    """Focus: инициализация."""
    f = Focus(focus_size=3)
    assert f.focus_size == 3
    assert f.swap_size == 30  # 3 * 10


def test_focus_add_overflow():
    """add: при полном фокусе — в своп."""
    f = Focus(focus_size=3)
    for i in range(5):
        f.add(f"p{i}", i)
    assert f.stats()["focused"] == 3
    assert f.stats()["swapped"] == 2


def test_focus_swap_limited():
    """add: своп ограничен swap_size (вытеснение)."""
    f = Focus(focus_size=3, swap_multiplier=2)  # swap_size = 6
    for i in range(20):
        f.add(f"p{i}", i)
    assert f.stats()["swapped"] <= 6
    assert f.stats()["total"] <= 3 + 6


def test_focus_zoom_out():
    """zoom: уменьшение k → лишние в своп."""
    f = Focus(focus_size=5)
    for i in range(5):
        f.add(f"p{i}", i)
    assert f.stats()["focused"] == 5
    f.zoom(2)
    assert f.stats()["focused"] == 2
    assert f.stats()["swapped"] == 3  # 3 ушли в своп


def test_focus_zoom_in():
    """zoom: увеличение k → из свопа в фокус."""
    f = Focus(focus_size=2)
    for i in range(5):
        f.add(f"p{i}", i)
    assert f.stats()["focused"] == 2
    assert f.stats()["swapped"] == 3
    f.zoom(4)
    assert f.stats()["focused"] == 4
    assert f.stats()["swapped"] == 1


def test_focus_remove_pulls_from_swap():
    """remove: из фокуса → подтянуть из свопа."""
    f = Focus(focus_size=2)
    for i in range(4):
        f.add(f"p{i}", i)
    assert f.stats()["focused"] == 2
    f.remove("p0")
    assert f.stats()["focused"] == 2  # подтянули из свопа


def test_focus_remove_nonexistent():
    """remove: несуществующий → False."""
    f = Focus(focus_size=3)
    assert f.remove("nonexistent") is False


def test_focus_contains():
    """contains: в фокусе или свопе."""
    f = Focus(focus_size=2)
    f.add("a", 1)
    f.add("b", 2)
    f.add("c", 3)  # в своп
    assert f.contains("a")
    assert f.contains("c")
    assert not f.contains("d")


def test_focus_order_copy():
    """order: копия (не ссылка)."""
    f = Focus(focus_size=3)
    f.add("a", 1)
    order = f.order()
    order.append("fake")
    assert "fake" not in f.order()


def test_focus_clear():
    """clear: очистка."""
    f = Focus(focus_size=3)
    f.add("a", 1)
    f.clear()
    assert len(f) == 0


def test_focus_zoom_invalid():
    """zoom: k < 1 → ValueError."""
    f = Focus(focus_size=3)
    try:
        f.zoom(0)
        assert False, "должно быть ValueError"
    except ValueError:
        pass