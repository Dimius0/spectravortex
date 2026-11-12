# test_scaling_snakes_grover.py
# 📈 Масштабирование: змейки и Гровер. N = 1M, 10M, 25M, 50M, 75M, 100M.
# Запуск: python test_scaling_snakes_grover.py [test_type] [k_list]
#   test_type: snakes | grover | both (по умолчанию both)
#   k_list: 1,2,4,8 (по умолчанию)
# Пример: python test_scaling_snakes_grover.py both 1,2,4

import time
import math
import random
import sys
import os
import multiprocessing as mp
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

def can_allocate(n, bytes_per_item=8, safety=1.5):
    """Хватит ли RAM на n элементов?"""
    need_gb = n * bytes_per_item * safety / (1024 ** 3)
    free_gb = get_ram_gb()
    return need_gb < free_gb, need_gb, free_gb

# ─────────────────────────────────────────────────────────────
# Змейка (та же, что в test_parallel_snakes.py)
# ─────────────────────────────────────────────────────────────

def _distance(a, b):
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2)

def snake_zone(points: List[Tuple[float, float]]) -> Tuple[List[int], float]:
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

def snake_single(points) -> Tuple[List[int], float, float]:
    start = time.time()
    route, length = snake_zone(points)
    return route, length, time.time() - start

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

def _worker_snake_packed(args):
    zone_id, points_zone, idx_list = args
    route, length = snake_zone(points_zone)
    return zone_id, route, length, idx_list

def parallel_snakes(points, k, use_processes=True):
    start = time.time()
    n = len(points)
    if k <= 1:
        route, length = snake_zone(points)
        return route, length, time.time() - start

    zones = _split_grid(points, k)
    args = []
    for zone_id, idx_list in zones:
        points_zone = [points[i] for i in idx_list]
        args.append((zone_id, points_zone, idx_list))

    if use_processes and len(args) > 1:
        try:
            ctx = mp.get_context('spawn')
            with ctx.Pool(processes=min(len(args), os.cpu_count() or 1)) as pool:
                results = pool.map(_worker_snake_packed, args)
        except Exception:
            results = [_worker_snake_packed(a) for a in args]
    else:
        results = [_worker_snake_packed(a) for a in args]

    final_route = []
    total_length = 0.0
    prev_last_point = None
    for zone_id, route_local, length_local, idx_list in results:
        global_route = [idx_list[i] for i in route_local]
        if not global_route:
            continue
        if prev_last_point is not None:
            total_length += _distance(prev_last_point, points[global_route[0]])
        total_length += length_local
        final_route.extend(global_route)
        prev_last_point = points[global_route[-1]]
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
# Гровер (исправленный: цели привязаны к полям)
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

def _worker_grover_multi_packed(args):
    field_id, data_chunk, target = args
    idx, elapsed = grover_subtract(data_chunk, target)
    return field_id, idx, elapsed

def grover_multi_targets_fixed(n, k, use_processes=True):
    """
    k полей. Поле i ищет СВОЮ цель target_i В СВОЁМ диапазоне.
    data генерируется так, чтобы target_i БЫЛА в поле i.
    Возвращает (results, time).
    """
    start = time.time()
    if k <= 1:
        # Одно поле: цель — n-1 (в конце)
        data = list(range(n))
        idx, _ = grover_subtract(data, n - 1)
        return [idx], time.time() - start

    # Генерируем data так, чтобы каждая цель была в своём поле
    field_size = n // k
    if field_size < 1:
        return [None] * k, time.time() - start

    data = []
    targets = []
    for i in range(k):
        start_i = i * field_size
        end_i = (i + 1) * field_size if i < k - 1 else n
        field_data = list(range(start_i, end_i))
        # Цель для поля i — последний элемент его диапазона
        target_i = end_i - 1
        targets.append(target_i)
        random.shuffle(field_data)  # перемешиваем внутри поля
        data.extend(field_data)

    # Готовим аргументы: поле i = data[i*field_size:(i+1)*field_size]
    args = []
    for i in range(k):
        start_i = i * field_size
        end_i = (i + 1) * field_size if i < k - 1 else n
        args.append((i, data[start_i:end_i], targets[i]))

    if use_processes and len(args) > 1:
        try:
            ctx = mp.get_context('spawn')
            with ctx.Pool(processes=min(len(args), os.cpu_count() or 1)) as pool:
                results_raw = pool.map(_worker_grover_multi_packed, args)
        except Exception:
            results_raw = [_worker_grover_multi_packed(a) for a in args]
    else:
        results_raw = [_worker_grover_multi_packed(a) for a in args]

    results = [None] * k
    for field_id, idx, _ in results_raw:
        if idx is not None:
            results[field_id] = field_id * field_size + idx

    return results, time.time() - start

def grover_sequential_targets_fixed(n, k):
    """
    Последовательно: k раз ищет свою цель в СВОЁМ диапазоне.
    """
    start = time.time()
    if k <= 1:
        data = list(range(n))
        idx, _ = grover_subtract(data, n - 1)
        return [idx], time.time() - start

    field_size = n // k
    results = []
    for i in range(k):
        start_i = i * field_size
        end_i = (i + 1) * field_size if i < k - 1 else n
        field_data = list(range(start_i, end_i))
        target_i = end_i - 1
        random.shuffle(field_data)
        idx, _ = grover_subtract(field_data, target_i)
        results.append(start_i + idx if idx is not None else None)

    return results, time.time() - start

# ─────────────────────────────────────────────────────────────
# Основной тест
# ─────────────────────────────────────────────────────────────

def run_snakes_test(sizes, k_list):
    print("\n" + "=" * 80)
    print("🐍 ЗМЕЙКИ: масштабирование")
    print("=" * 80)

    for N in sizes:
        ok, need_gb, free_gb = can_allocate(N, bytes_per_item=16, safety=2.0)
        if not ok:
            print(f"\n⏭️  N={N:,}: пропуск (нужно ~{need_gb:.1f} GB, свободно {free_gb:.1f} GB)")
            continue

        print(f"\n📊 N={N:,} (нужно ~{need_gb:.1f} GB, свободно {free_gb:.1f} GB)")
        random.seed(42)
        points = [(random.random() * 100, random.random() * 100) for _ in range(N)]

        route_s, length_s, time_s = snake_single(points)
        ok_s = check_permutation(route_s, N)
        print(f"   Одна змея: {time_s:.3f} сек, permutation {'✅' if ok_s else '❌'}, длина {length_s:.1f}")

        for k in k_list:
            if k > N:
                continue
            route_k, length_k, time_k = parallel_snakes(points, k, use_processes=True)
            ok_k = check_permutation(route_k, N)
            speedup = time_s / time_k if time_k > 0 else 0
            delta_len = (length_k / length_s - 1) * 100 if length_s > 0 else 0
            print(f"   k={k:>2}: {time_k:>8.3f} сек, ×{speedup:>5.2f}, permutation {'✅' if ok_k else '❌'}, Δ длины {delta_len:>+6.1f}%")

        del points
        import gc
        gc.collect()

def run_grover_test(sizes, k_list):
    print("\n" + "=" * 80)
    print("🔍 ГРОВЕР: масштабирование (много целей, цели привязаны к полям)")
    print("=" * 80)

    for N in sizes:
        ok, need_gb, free_gb = can_allocate(N, bytes_per_item=8, safety=2.0)
        if not ok:
            print(f"\n⏭️  N={N:,}: пропуск (нужно ~{need_gb:.1f} GB, свободно {free_gb:.1f} GB)")
            continue

        print(f"\n📊 N={N:,} (нужно ~{need_gb:.1f} GB, свободно {free_gb:.1f} GB)")

        # Базовый (одна цель)
        random.seed(42)
        data = list(range(N))
        random.shuffle(data)
        target = N - 1
        idx_base, time_base = grover_subtract(data, target)
        print(f"   Одна цель (базовый): idx={idx_base}, {time_base:.4f} сек")

        del data
        import gc
        gc.collect()

        for k in k_list:
            if k > N:
                continue
            # Последовательно
            results_seq, time_seq = grover_sequential_targets_fixed(N, k)
            found_seq = sum(1 for r in results_seq if r is not None)
            # Параллельно
            results_par, time_par = grover_multi_targets_fixed(N, k, use_processes=True)
            found_par = sum(1 for r in results_par if r is not None)
            speedup = time_seq / time_par if time_par > 0 else 0
            print(f"   k={k:>2}: послед. {time_seq:>8.3f} сек (found={found_seq}/{k}), паралл. {time_par:>8.3f} сек (found={found_par}/{k}), ×{speedup:>5.2f}")

def main():
    test_type = sys.argv[1] if len(sys.argv) > 1 else 'both'
    k_list = [int(x) for x in sys.argv[2].split(',')] if len(sys.argv) > 2 else [1, 2, 4, 8]

    sizes = [100_000, 500_000, 1_000_000, 2_000_000]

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

    print(f"\n📋 Размеры: {[f'{s:,}' for s in sizes]}")
    print(f"📋 k: {k_list}")

    if test_type in ('snakes', 'both'):
        run_snakes_test(sizes, k_list)
    if test_type in ('grover', 'both'):
        run_grover_test(sizes, k_list)

if __name__ == '__main__':
    main()