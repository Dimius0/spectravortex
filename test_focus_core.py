# test_focus_core.py
import random
import time
from core.focus_core import FocusCore
from core.tees_incremental_zmeyka import IncrementalZmeyka


def test_single_core(n=10000):
    random.seed(42)
    points = [(random.random() * 100, random.random() * 100) for _ in range(n)]
    core = FocusCore(core_id=0, focus_size=3)
    for i, (x, y) in enumerate(points):
        core.add(x, y, i)
    print(f"  N={n}: focused={len(core._focused)}, swap={len(core._swap)}, "
          f"total={core.stats()['total']}")
    return core


def test_order_speed(n=100000):
    random.seed(42)
    points = [(random.random() * 100, random.random() * 100) for _ in range(n)]

    # ── FocusCore ──
    core = FocusCore(core_id=0, focus_size=3)

    t0 = time.perf_counter()
    for i, (x, y) in enumerate(points):
        core.add(x, y, i)
    t_add = time.perf_counter() - t0

    # order — только фокус (3 точки), мерим в цикле
    N_ITER = 1000
    t0 = time.perf_counter()
    for _ in range(N_ITER):
        order = core.order()
    t_order = (time.perf_counter() - t0) / N_ITER

    # order_all — все живые, O(n), мерим в цикле (меньше итераций)
    N_ITER_ALL = 100
    t0 = time.perf_counter()
    for _ in range(N_ITER_ALL):
        order_all = core.order_all()
    t_order_all = (time.perf_counter() - t0) / N_ITER_ALL

    # ── IncrementalZmeyka ──
    z = IncrementalZmeyka(n_rows_hint=max(1, int(n ** 0.5)))

    t0 = time.perf_counter()
    for i, (x, y) in enumerate(points):
        z.add(x, y, i)
    t_add_z = time.perf_counter() - t0

    t0 = time.perf_counter()
    order_z = z.order()
    t_order_z = time.perf_counter() - t0

    # ── Вывод ──
    print(f"\n  N={n}:")
    print(f"    FocusCore:     add={t_add:.4f}s, order={t_order:.6f}s ({len(order)} точек)")
    print(f"    FocusCore:     order_all={t_order_all:.4f}s ({len(order_all)} точек)")
    print(f"    Incremental:   add={t_add_z:.4f}s, order={t_order_z:.4f}s ({len(order_z)} точек)")

    if t_order > 0:
        print(f"    Ускорение order: {t_order_z / t_order:.0f}x")
    else:
        print(f"    Ускорение order: ∞ (быстрее таймера)")

    if t_order_all > 0:
        print(f"    order_all / order: {t_order_all / t_order:.0f}x медленнее")
    else:
        print(f"    order_all / order: —")


if __name__ == '__main__':
    print("=" * 60)
    print("🎯 FocusCore — тест")
    print("=" * 60)
    test_single_core(10000)
    test_order_speed(100000)
    test_order_speed(200000)
    print("\n✅ Готово.")