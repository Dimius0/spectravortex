# test_threads_gpu_battle.py
# 🥊 Батл: threads vs processes vs GPU. Честно: без spawn-overhead, с проверкой RAM.
# Запуск: python test_threads_gpu_battle.py [test_type] [N]
#   test_type: grover | snakes | gpu | both
# Пример: python test_threads_gpu_battle.py both 1000000

import time
import math
import random
import sys
import os
import threading
from typing import List, Tuple, Optional

# ─────────────────────────────────────────────────────────────
# Утилиты
# ─────────────────────────────────────────────────────────────

def get_ram_gb():
    try:
        import psutil
        return psutil.virtual_memory().available / (1024 ** 3)
    except Exception:
        return 1.0

def can_allocate(n, bytes_per_item=8, safety=2.5):
    need_gb = n * bytes_per_item * safety / (1024 ** 3)
    free_gb = get_ram_gb()
    return need_gb < free_gb, need_gb, free_gb

# ─────────────────────────────────────────────────────────────
# Гровер: threads (NumPy отпускает GIL)
# ─────────────────────────────────────────────────────────────

def grover_subtract(data, target):
    import numpy as np
    start = time.time()
    arr = np.asarray(data, dtype=np.int64)
    diff = np.abs(arr - target)
    idx = int(np.argmin(diff))
    elapsed = time.time() - start
    if diff[idx] == 0:
        return idx, elapsed
    return None, elapsed

def grover_threads(data, target, n_threads):
    """
    Гровер на threads: делит data на n_threads частей, каждая в своём потоке.
    NumPy отпускает GIL на C-уровне, поэтому потоки работают параллельно.
    """
    import numpy as np
    start = time.time()
    n = len(data)
    if n_threads <= 1:
        idx, _ = grover_subtract(data, target)
        return idx, time.time() - start

    arr = np.asarray(data, dtype=np.int64)
    part_size = max(1, n // n_threads)
    results = [None] * n_threads
    lock = threading.Lock()

    def worker(tid):
        start_i = tid * part_size
        end_i = (tid + 1) * part_size if tid < n_threads - 1 else n
        if start_i >= end_i:
            return
        chunk = arr[start_i:end_i]
        diff = np.abs(chunk - target)
        local_idx = int(np.argmin(diff))
        if diff[local_idx] == 0:
            with lock:
                if results[tid] is None:
                    results[tid] = start_i + local_idx

    threads = []
    for tid in range(n_threads):
        t = threading.Thread(target=worker, args=(tid,))
        threads.append(t)
        t.start()
    for t in threads:
        t.join()

    for r in results:
        if r is not None:
            return r, time.time() - start
    return None, time.time() - start

def grover_sequential(data, target, k):
    """k раз последовательно (для сравнения)."""
    start = time.time()
    last_idx = None
    for _ in range(k):
        idx, _ = grover_subtract(data, target)
        last_idx = idx
    return last_idx, time.time() - start

# ─────────────────────────────────────────────────────────────
# Змейка: threads (чистый Python, GIL будет мешать)
# ─────────────────────────────────────────────────────────────

def _distance(a, b):
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2)

def snake_zone(points):
    n = len(points)
    if n == 0:
        return [], 0.0
    if n == 1:
        return [0], 0.0
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    area = max(1e-9, (max_x - min_x) * (max_y - min_y))
    cell_size = max(1e-9, math.sqrt(area / n))
    grid = {}
    for i, (x, y) in enumerate(points):
        cx = int((x - min_x) / cell_size)
        cy = int((y - min_y) / cell_size)
        grid.setdefault((cx, cy), []).append(i)
    cells = sorted(grid.keys(), key=lambda c: (c[1], c[0]))
    rows = {}
    for (cx, cy) in cells:
        rows.setdefault(cy, []).append(cx)
    route = []
    for cy in sorted(rows.keys()):
        cxs = sorted(rows[cy])
        if cy % 2 == 1:
            cxs = cxs[::-1]
        for cx in cxs:
            cell_points = grid[(cx, cy)]
            cell_points.sort(key=lambda i: (points[i][0] + points[i][1], points[i][0]))
            route.extend(cell_points)
    length = 0.0
    for i in range(len(route) - 1):
        length += _distance(points[route[i]], points[route[i + 1]])
    if len(route) > 1:
        length += _distance(points[route[-1]], points[route[0]])
    return route, length

def _split_grid(points, k):
    n = len(points)
    if k <= 1:
        return [(0, points)]
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    side = int(math.ceil(math.sqrt(k)))
    cell_w = max(1e-9, (max_x - min_x) / side)
    cell_h = max(1e-9, (max_y - min_y) / side)
    zones = {}
    for i, (x, y) in enumerate(points):
        cx = min(side - 1, int((x - min_x) / cell_w)) if cell_w > 0 else 0
        cy = min(side - 1, int((y - min_y) / cell_h)) if cell_h > 0 else 0
        zones.setdefault((cx, cy), []).append(i)
    result = []
    for cy in range(side):
        for cx in range(side):
            if (cx, cy) in zones:
                result.append(((cx, cy), zones[(cx, cy)]))
    return result

def snake_threads(points, k):
    """k зон, каждая в своём потоке. GIL будет мешать."""
    start = time.time()
    n = len(points)
    if k <= 1:
        route, length = snake_zone(points)
        return route, length, time.time() - start
    zones = _split_grid(points, k)
    results = [None] * len(zones)
    lock = threading.Lock()

    def worker(zid, idx_list):
        points_zone = [points[i] for i in idx_list]
        route, length = snake_zone(points_zone)
        with lock:
            results[zid] = (route, length, idx_list)

    threads = []
    for zid, (zone_id, idx_list) in enumerate(zones):
        t = threading.Thread(target=worker, args=(zid, idx_list))
        threads.append(t)
        t.start()
    for t in threads:
        t.join()

    final_route = []
    total_length = 0.0
    prev_last = None
    for r in results:
        if r is None:
            continue
        route_local, length_local, idx_list = r
        global_route = [idx_list[i] for i in route_local]
        if not global_route:
            continue
        if prev_last is not None:
            total_length += _distance(prev_last, points[global_route[0]])
        total_length += length_local
        final_route.extend(global_route)
        prev_last = points[global_route[-1]]
    if len(final_route) > 1:
        total_length += _distance(points[final_route[-1]], points[final_route[0]])
    return final_route, total_length, time.time() - start

def check_permutation(route, n):
    if len(route) != n:
        return False
    seen = [False] * n
    for i in route:
        if i < 0 or i >= n or seen[i]:
            return False
        seen[i] = True
    return all(seen)

# ─────────────────────────────────────────────────────────────
# GPU: только Гровер, с кэшированием на GPU
# ─────────────────────────────────────────────────────────────

def gpu_grover_cached(n, target):
    """
    GPU: данные уже на GPU (cp.arange). Копирование НЕ входит в замер.
    """
    try:
        import cupy as cp
    except ImportError:
        return None, 0.0

    try:
        # Генерация на GPU (не входит в замер)
        data_gpu = cp.arange(n, dtype=cp.int64)
        cp.cuda.Stream.null.synchronize()

        # Замер только поиска
        start = time.time()
        result = cp.where(data_gpu == target)[0]
        idx = int(result[0]) if len(result) else None
        cp.cuda.Stream.null.synchronize()
        elapsed = time.time() - start
        return idx, elapsed
    except Exception as e:
        print(f"   ⚠️ GPU ошибка: {e}")
        return None, 0.0

# ─────────────────────────────────────────────────────────────
# Основной тест
# ─────────────────────────────────────────────────────────────

def run_grover_battle(N, k_list):
    print("\n" + "=" * 80)
    print(f"🔍 ГРОВЕР: threads vs последовательно vs GPU. N={N:,}")
    print("=" * 80)

    ok, need_gb, free_gb = can_allocate(N, bytes_per_item=8, safety=2.5)
    if not ok:
        print(f"⏭️  Пропуск: нужно ~{need_gb:.1f} GB, свободно {free_gb:.1f} GB")
        return

    random.seed(42)
    data = list(range(N))
    random.shuffle(data)
    target = N - 1

    # Одна цель, базовый
    idx_base, time_base = grover_subtract(data, target)
    print(f"\n📊 Одна цель (базовый): idx={idx_base}, {time_base:.4f} сек")

    # Последовательно k раз
    print(f"\n📊 Последовательно (k раз одна цель):")
    for k in k_list:
        idx_s, time_s = grover_sequential(data, target, k)
        print(f"   k={k:>2}: {time_s:>8.4f} сек, idx={idx_s}")

    # Threads
    print(f"\n📊 Threads (k потоков, NumPy отпускает GIL):")
    print(f"   {'k':>4} | {'Время':>10} | {'vs базовый':>12} | {'idx':>10}")
    print(f"   {'-'*4}-+-{'-'*10}-+-{'-'*12}-+-{'-'*10}")
    for k in k_list:
        idx_t, time_t = grover_threads(data, target, k)
        speedup = time_base / time_t if time_t > 0 else 0
        print(f"   {k:>4} | {time_t:>10.4f} | {speedup:>11.2f}× | {idx_t:>10}")

    # GPU (только если N ≤ 100M, иначе VRAM не хватит)
    if N <= 100_000_000:
        idx_gpu, time_gpu = gpu_grover_cached(N, target)
        if idx_gpu is not None:
            speedup = time_base / time_gpu if time_gpu > 0 else 0
            print(f"\n📊 GPU (данные уже на GPU, без копирования):")
            print(f"   Время: {time_gpu:.4f} сек, idx={idx_gpu}")
            print(f"   Ускорение vs CPU базовый: ×{speedup:.2f}")
            print(f"   ⚠️  Это НЕ Гровер. Это линейный поиск. Но с кэшированием — честно.")
        else:
            print(f"\n📊 GPU: недоступен или ошибка")
    else:
        print(f"\n📊 GPU: пропуск (N={N:,} > 100M, VRAM не хватит)")

    del data
    import gc
    gc.collect()

def run_snakes_battle(N, k_list):
    print("\n" + "=" * 80)
    print(f"🐍 ЗМЕЙКИ: threads vs последовательно. N={N:,}")
    print("=" * 80)

    ok, need_gb, free_gb = can_allocate(N, bytes_per_item=16, safety=2.5)
    if not ok:
        print(f"⏭️  Пропуск: нужно ~{need_gb:.1f} GB, свободно {free_gb:.1f} GB")
        return

    random.seed(42)
    points = [(random.random() * 100, random.random() * 100) for _ in range(N)]

    # Одна змея
    start = time.time()
    route_s, length_s = snake_zone(points)
    time_single = time.time() - start
    ok_s = check_permutation(route_s, N)
    print(f"\n📊 Одна змея: {time_single:.3f} сек, permutation {'✅' if ok_s else '❌'}, длина {length_s:.1f}")

    # Threads
    print(f"\n📊 Threads (k потоков, чистый Python — GIL будет мешать):")
    print(f"   {'k':>4} | {'Время':>10} | {'Ускорение':>10} | {'Permutation':>12} | {'Δ длины':>10}")
    print(f"   {'-'*4}-+-{'-'*10}-+-{'-'*10}-+-{'-'*12}-+-{'-'*10}")
    for k in k_list:
        if k > N:
            continue
        route_k, length_k, time_k = snake_threads(points, k)
        ok_k = check_permutation(route_k, N)
        speedup = time_single / time_k if time_k > 0 else 0
        delta_len = (length_k / length_s - 1) * 100 if length_s > 0 else 0
        print(f"   {k:>4} | {time_k:>10.3f} | {speedup:>9.2f}× | {'✅' if ok_k else '❌':>12} | {delta_len:>+9.1f}%")

    print(f"\n   ⚠️  Если ускорения нет — это GIL. Змейка не для threads, она для процессов.")
    print(f"   ⚠️  Для процессов — spawn overhead. Для 16 ядер — будет лучше.")

    del points
    import gc
    gc.collect()

def main():
    test_type = sys.argv[1] if len(sys.argv) > 1 else 'both'
    N = int(sys.argv[2]) if len(sys.argv) > 2 else 1_000_000
    k_list = [1, 2, 4, 8]

    print(f"🖥️  CPU: {os.cpu_count()} ядер")
    try:
        import psutil
        print(f"💾 RAM: {psutil.virtual_memory().total / 1024**3:.1f} GB, свободно {psutil.virtual_memory().available / 1024**3:.1f} GB")
    except Exception:
        pass
    try:
        import cupy as cp
        print(f"🎮 GPU: cupy {cp.__version__}")
    except ImportError:
        print(f"🎮 GPU: cupy недоступен")

    if test_type in ('grover', 'both'):
        run_grover_battle(N, k_list)
    if test_type in ('snakes', 'both'):
        run_snakes_battle(N, k_list)

if __name__ == '__main__':
    main()