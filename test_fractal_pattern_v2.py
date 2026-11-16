# test_pattern_breakdown.py
# 🔍 Вскрытие: что именно стоит 25 мс и 52 мс

import sys
import os
import time
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'core'))
sys.path.insert(0, '.')

from tees_fractal_network import _find_pattern_vectorized

try:
    import cupy as cp
    GPU = True
except ImportError:
    GPU = False


def make_field_and_pattern(N=2000, ph=10, pw=10):
    pattern = np.zeros((ph, pw), dtype=np.int32)
    pattern[0, :] = 1; pattern[-1, :] = 1
    pattern[:, 0] = 1; pattern[:, -1] = 1
    pattern[4:6, :] = 1; pattern[:, 4:6] = 1

    field = np.zeros((N, N), dtype=np.int32)
    field[100:110, 200:210] = pattern
    field[1500:1510, 800:810] = pattern
    return field, pattern


def breakdown_direct(field, pattern):
    """Прямой вызов, разложенный на этапы."""
    if not GPU:
        return None
    XP = cp

    t = {}

    t0 = time.perf_counter()
    field_gpu = XP.asarray(field)
    pattern_gpu = XP.asarray(pattern)
    t['asarray'] = (time.perf_counter() - t0) * 1000

    ph, pw = pattern_gpu.shape
    cy, cx = ph // 2, pw // 2
    val = pattern_gpu[cy, cx]

    t0 = time.perf_counter()
    ys, xs = XP.where(field_gpu == val)
    t['where'] = (time.perf_counter() - t0) * 1000

    h, w = field_gpu.shape
    y0s = ys - cy
    x0s = xs - cx
    valid = (y0s >= 0) & (x0s >= 0) & (y0s + ph <= h) & (x0s + pw <= w)
    y0s = y0s[valid]; x0s = x0s[valid]

    t0 = time.perf_counter()
    dy = XP.arange(ph); dx = XP.arange(pw)
    yy = y0s[:, None, None] + dy[None, :, None]
    xx = x0s[:, None, None] + dx[None, None, :]
    windows = field_gpu[yy, xx]
    matches = XP.all(windows == pattern_gpu, axis=(-2, -1))
    idx = XP.where(matches)[0]
    t['plancard'] = (time.perf_counter() - t0) * 1000

    t0 = time.perf_counter()
    idx_np = idx.get()
    result = [(int(y0s[i].item()), int(x0s[i].item())) for i in idx_np]
    t['get'] = (time.perf_counter() - t0) * 1000

    return t, result


def test_breakdown():
    print("\n" + "=" * 60)
    print("🔍 ТЕСТ A: Вскрытие прямого вызова по этапам")
    print("=" * 60)

    field, pattern = make_field_and_pattern()

    # Прогрев
    print("  🔥 Прогрев...")
    _ = _find_pattern_vectorized(field, pattern)
    print("  🔥 Готово\n")

    for i in range(5):
        t, result = breakdown_direct(field, pattern)
        total = sum(t.values())
        print(f"  [{i+1}] total={total:.2f} мс | "
              f"asarray={t['asarray']:.2f} | "
              f"where={t['where']:.2f} | "
              f"plancard={t['plancard']:.2f} | "
              f"get={t['get']:.2f} | "
              f"найдено={len(result)}")


def test_bimodality():
    print("\n" + "=" * 60)
    print("🔍 ТЕСТ B: Бимодальность — 15 вызовов подряд")
    print("=" * 60)

    field, pattern = make_field_and_pattern()

    print("  🔥 Прогрев...")
    _ = _find_pattern_vectorized(field, pattern)
    print("  🔥 Готово\n")

    times = []
    for i in range(15):
        t0 = time.perf_counter()
        result = _find_pattern_vectorized(field, pattern)
        t1 = time.perf_counter()
        dt = (t1 - t0) * 1000
        times.append(dt)
        print(f"  [{i+1:2d}] {dt:6.2f} мс  найдено={len(result)}")

    # Гистограмма: 25 vs 50
    low = sum(1 for x in times if x < 38)
    high = sum(1 for x in times if x >= 38)
    print(f"\n  📊 <38 мс: {low} | >=38 мс: {high}")
    print(f"  📊 Среднее: {sum(times)/len(times):.2f} мс")


def test_with_fractal():
    print("\n" + "=" * 60)
    print("🔍 ТЕСТ C: Через фрактал — 5 задач")
    print("=" * 60)

    from tees_fractal_network import AdaptiveFractal, Task
    from tees_economy import TEESEconomy

    field, pattern = make_field_and_pattern()

    fractal = AdaptiveFractal("B", max_depth=2)
    fractal.economy = TEESEconomy()

    print("  🔥 Прогрев...")
    _ = _find_pattern_vectorized(field, pattern)
    print("  🔥 Готово\n")

    for i in range(5):
        task = Task(id=f"b_{i}", type="pattern", priority=10,
                    data={"field": field, "pattern": pattern})
        fractal.receive_task(task)
        t0 = time.perf_counter()
        fractal._process_queue()
        t1 = time.perf_counter()
        dt = (t1 - t0) * 1000
        result = task.data.get("_result", {})
        print(f"  [{i+1}] {dt:6.2f} мс  найдено={result.get('count', '?')}")


if __name__ == "__main__":
    print("🔍 Вскрытие: что стоит 25 мс и 52 мс")
    test_breakdown()
    test_bimodality()
    test_with_fractal()
    print("\n✅ Готово")