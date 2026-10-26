# test_incremental_zmeyka.py
# 🐍 Тест: потоковая змея (incremental_zmeyka) — add/remove/order
#
# Запуск:
#   python test_incremental_zmeyka.py            # базовый + доп. тесты
#   python test_incremental_zmeyka.py --large    # + 1M (может быть медленно)

import sys
import os
import math
import random
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'core'))

from core.tees_incremental_zmeyka import IncrementalZmeyka


def route_distance(route, points):
    n = len(route)
    if n < 2:
        return 0.0
    total = 0.0
    for k in range(n):
        a = points[route[k]]
        b = points[route[(k + 1) % n]]
        dx = a[0] - b[0]
        dy = a[1] - b[1]
        total += math.sqrt(dx * dx + dy * dy)
    return total


# ---------- Базовый прогон ----------

def run_basic():
    print("=" * 60)
    print("🐍 Потоковая змея: add / remove / order")
    print("=" * 60)

    for n in [100, 1000, 10000]:
        random.seed(42)
        points = [(random.random() * 100, random.random() * 100) for _ in range(n)]

        # 1. Вставка по одной
        t0 = time.time()
        inc = IncrementalZmeyka(n_rows_hint=max(1, int(math.sqrt(n))))
        for i, (x, y) in enumerate(points):
            inc.add(x, y, i)
        t_add = time.time() - t0

        # 2. Порядок
        t0 = time.time()
        order = inc.order()
        t_order = time.time() - t0

        # 3. Метрики
        dist = route_distance(order, points)
        stats = inc.stats()

        print(f"\nN={n}:")
        print(f"  первые 10 (order): {order[:10]}")
        print(f"  первые 10 (points): {[points[i] for i in order[:10]]}")
        print(f"  n_rows: {inc.n_rows}, rows_used: {stats['rows_used']}")
        print(f"  add:    {t_add:.4f} сек")
        print(f"  order:  {t_order:.4f} сек")
        print(f"  dist:   {dist:.2f}  dist/N: {dist/n:.4f}")
        print(f"  stats:  {stats}")

        # 4. Удаление половины
        t0 = time.time()
        for i in range(0, n, 2):
            inc.remove(i)
        t_remove = time.time() - t0

        order2 = inc.order()
        stats2 = inc.stats()

        print(f"  remove: {t_remove:.4f} сек")
        print(f"  после удаления: count={len(order2)}, stats={stats2}")

    print("=" * 60)


# ---------- Дополнительные тесты ----------

def test_determinism():
    """Один и тот же сценарий дважды — order() должен совпасть."""
    random.seed(42)
    pts = [(random.random() * 100, random.random() * 100) for _ in range(500)]
    z1 = IncrementalZmeyka(n_rows_hint=20)
    z2 = IncrementalZmeyka(n_rows_hint=20)
    for i, (x, y) in enumerate(pts):
        z1.add(x, y, i)
        z2.add(x, y, i)
    assert z1.order() == z2.order(), "детерминизм нарушен"
    print("✅ детерминизм: order() совпадает")


def test_lifecycle():
    """Создать → удалить → создать снова."""
    z = IncrementalZmeyka(n_rows_hint=10)
    for i in range(100):
        z.add(i, i % 10, i)
    for i in range(0, 100, 2):
        z.remove(i)
    for i in range(100, 200):
        z.add(i, i % 10, i)
    assert len(z) == 150, f"count={len(z)}, ожидалось 150"
    assert z.contains(1) is True
    assert z.contains(0) is False
    assert z.contains(150) is True
    assert len(z.order()) == 150
    assert len(list(z.points_in_order())) == 150
    print("✅ lifecycle: 100 add, 50 remove, 100 add → 150, order ок")


def test_empty():
    """Пустая змея — не падает."""
    z = IncrementalZmeyka()
    assert z.order() == []
    assert len(z) == 0
    assert z.remove(999) is False
    print("✅ пустая змея: order=[], len=0, remove→False")


def test_duplicate_add():
    """Повторный add того же pid — False, count не растёт."""
    z = IncrementalZmeyka()
    assert z.add(1.0, 2.0, 42) is True
    assert z.add(1.0, 2.0, 42) is False
    assert len(z) == 1
    print("✅ дубликат add: повторный pid → False, count не растёт")


def test_remove_twice():
    """Повторный remove — False, count не падает ниже 0."""
    z = IncrementalZmeyka()
    z.add(1.0, 2.0, 42)
    assert z.remove(42) is True
    assert z.remove(42) is False
    assert len(z) == 0
    print("✅ дубликат remove: повторный → False, count=0")


# ---------- Large (опционально) ----------

def run_large():
    print("\n" + "=" * 60)
    print("🐍 Large: 1M (может быть медленно на 4 GB RAM)")
    print("=" * 60)
    n = 1_000_000
    random.seed(42)
    points = [(random.random() * 100, random.random() * 100) for _ in range(n)]

    t0 = time.time()
    inc = IncrementalZmeyka(n_rows_hint=int(math.sqrt(n)))
    for i, (x, y) in enumerate(points):
        inc.add(x, y, i)
    t_add = time.time() - t0

    t0 = time.time()
    order = inc.order()
    t_order = time.time() - t0

    dist = route_distance(order, points)
    print(f"N={n}:")
    print(f"  add:    {t_add:.2f} сек")
    print(f"  order:  {t_order:.2f} сек")
    print(f"  dist:   {dist:.2f}  dist/N: {dist/n:.4f}")
    print(f"  stats:  {inc.stats()}")

    t0 = time.time()
    for i in range(0, n, 2):
        inc.remove(i)
    t_remove = time.time() - t0
    print(f"  remove: {t_remove:.2f} сек")
    print(f"  после:  count={inc.count}, stats={inc.stats()}")


# ---------- Точка входа ----------

if __name__ == "__main__":
    run_basic()

    print("\n" + "=" * 60)
    print("🧪 Дополнительные тесты")
    print("=" * 60)
    test_determinism()
    test_lifecycle()
    test_empty()
    test_duplicate_add()
    test_remove_twice()
    print("=" * 60)

    if "--large" in sys.argv:
        run_large()