# test_pattern_cached.py
# 🚀 Кэширование поля на GPU: убираем asarray, получаем ×2

import sys
import os
import time
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'core'))
sys.path.insert(0, '.')

try:
    import cupy as cp
    GPU = True
except ImportError:
    GPU = False

from tees_fractal_network import _find_pattern_vectorized


def make_field_and_pattern(N=2000, ph=10, pw=10):
    pattern = np.zeros((ph, pw), dtype=np.int32)
    pattern[0, :] = 1; pattern[-1, :] = 1
    pattern[:, 0] = 1; pattern[:, -1] = 1
    pattern[4:6, :] = 1; pattern[:, 4:6] = 1

    field = np.zeros((N, N), dtype=np.int32)
    field[100:110, 200:210] = pattern
    field[1500:1510, 800:810] = pattern
    return field, pattern


def find_pattern_cached(field_gpu, pattern_gpu):
    """
    То же, что _find_pattern_vectorized, но field и pattern — уже на GPU.
    Никакого asarray. Только where + plancard + get.
    """
    XP = cp
    h, w = field_gpu.shape
    ph, pw = pattern_gpu.shape

    cy, cx = ph // 2, pw // 2
    val = pattern_gpu[cy, cx]

    # Десантирование
    ys, xs = XP.where(field_gpu == val)
    if len(ys) == 0:
        return []

    y0s = ys - cy
    x0s = xs - cx
    valid = (y0s >= 0) & (x0s >= 0) & (y0s + ph <= h) & (x0s + pw <= w)
    y0s = y0s[valid]; x0s = x0s[valid]
    if len(y0s) == 0:
        return []

    # Плацдарм
    dy = XP.arange(ph); dx = XP.arange(pw)
    yy = y0s[:, None, None] + dy[None, :, None]
    xx = x0s[:, None, None] + dx[None, None, :]
    windows = field_gpu[yy, xx]
    matches = XP.all(windows == pattern_gpu, axis=(-2, -1))
    idx = XP.where(matches)[0]
    idx = idx.get()

    return [(int(y0s[i].item()), int(x0s[i].item())) for i in idx]


def test_cached_vs_uncached():
    print("\n" + "=" * 60)
    print("🚀 ТЕСТ: Кэширование поля на GPU (×2?)")
    print("=" * 60)

    if not GPU:
        print("  ⚠️ GPU недоступен")
        return

    field, pattern = make_field_and_pattern()

    # Прогрев
    print("  🔥 Прогрев...")
    _ = _find_pattern_vectorized(field, pattern)
    print("  🔥 Готово\n")

    # ── Без кэша (каждый раз asarray) ──
    print("  📦 Без кэша (каждый раз asarray):")
    times_uncached = []
    for i in range(10):
        t0 = time.perf_counter()
        result = _find_pattern_vectorized(field, pattern)
        t1 = time.perf_counter()
        dt = (t1 - t0) * 1000
        times_uncached.append(dt)
        print(f"    [{i+1:2d}] {dt:6.2f} мс  найдено={len(result)}")

    # ── С кэшем (поле уже на GPU) ──
    print("\n  🚀 С кэшем (поле уже на GPU):")
    field_gpu = cp.asarray(field)
    pattern_gpu = cp.asarray(pattern)

    times_cached = []
    for i in range(10):
        t0 = time.perf_counter()
        result = find_pattern_cached(field_gpu, pattern_gpu)
        t1 = time.perf_counter()
        dt = (t1 - t0) * 1000
        times_cached.append(dt)
        print(f"    [{i+1:2d}] {dt:6.2f} мс  найдено={len(result)}")

    # ── Итог ──
    avg_uncached = sum(times_uncached) / len(times_uncached)
    avg_cached = sum(times_cached) / len(times_cached)

    print("\n  📊 ИТОГ:")
    print(f"    Без кэша:  {avg_uncached:.2f} мс (среднее)")
    print(f"    С кэшем:   {avg_cached:.2f} мс (среднее)")
    print(f"    Ускорение: ×{avg_uncached / avg_cached:.2f}")

    # ── Свобода памяти ──
    cp.get_default_memory_pool().free_all_blocks()
    print("\n  🧹 Пул памяти cupy очищен")


if __name__ == "__main__":
    print("🚀 Кэширование поля на GPU")
    test_cached_vs_uncached()
    print("\n✅ Готово")