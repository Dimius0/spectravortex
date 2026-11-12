# test_parallel_snakes.py
# 🐍 Батл: одна змея vs k змеек. Критерий — время обхода всех точек (не длина).
# Запуск: python test_parallel_snakes.py [N] [k_list]
# Пример: python test_parallel_snakes.py 1000000 1,2,4,8

import time
import math
import random
import sys
import os
import multiprocessing as mp
from typing import List, Tuple, Optional

# ─────────────────────────────────────────────────────────────
# Базовая змея (как в test_zmeyka.py, но без лишнего)
# ─────────────────────────────────────────────────────────────

def _distance(a, b):
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2)

def snake_zone(points: List[Tuple[float, float]]) -> Tuple[List[int], float]:
    """
    Одна змея на подмножестве точек.
    Возвращает (route, length).
    route — индексы ВНУТРИ points (0..len(points)-1).
    """
    n = len(points)
    if n == 0:
        return [], 0.0
    if n == 1:
        return [0], 0.0

    # Фрактальная сетка: cell_size = sqrt(area / n)
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    area = max(1e-9, (max_x - min_x) * (max_y - min_y))
    cell_size = max(1e-9, math.sqrt(area / n))
    if cell_size < 1e-9:
        cell_size = 1e-9

    # Раскладываем по клеткам
    grid = {}
    for i, (x, y) in enumerate(points):
        cx = int((x - min_x) / cell_size)
        cy = int((y - min_y) / cell_size)
        grid.setdefault((cx, cy), []).append(i)

    # Обход клеток змейкой (по y, потом по x — туда-сюда)
    cells = sorted(grid.keys(), key=lambda c: (c[1], c[0]))
    route = []
    # Группируем по строкам cy
    rows = {}
    for (cx, cy) in cells:
        rows.setdefault(cy, []).append(cx)

    for cy in sorted(rows.keys()):
        cxs = sorted(rows[cy])
        if cy % 2 == 1:
            cxs = cxs[::-1]  # змейка: туда-сюда
        for cx in cxs:
            cell_points = grid[(cx, cy)]
            # Внутри клетки — по x+y (детерминированно)
            cell_points.sort(key=lambda i: (points[i][0] + points[i][1], points[i][0]))
            route.extend(cell_points)

    # Длина (для справки)
    length = 0.0
    for i in range(len(route) - 1):
        length += _distance(points[route[i]], points[route[i + 1]])
    if len(route) > 1:
        length += _distance(points[route[-1]], points[route[0]])

    return route, length

def snake_single(points: List[Tuple[float, float]]) -> Tuple[List[int], float, float]:
    """Одна змея на всём поле. Возвращает (route, length, time)."""
    start = time.time()
    route, length = snake_zone(points)
    elapsed = time.time() - start
    return route, length, elapsed

# ─────────────────────────────────────────────────────────────
# Параллельные змейки
# ─────────────────────────────────────────────────────────────

def _split_grid(points, k):
    """
    Разделяет поле на k зон по сетке sqrt(k) x sqrt(k).
    Возвращает список (zone_id, points_zone).
    """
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

    # Возвращаем зоны в детерминированном порядке (по cy, cx)
    result = []
    for cy in range(side):
        for cx in range(side):
            if (cx, cy) in zones:
                result.append(((cx, cy), zones[(cx, cy)]))
    return result

def _worker_snake(args):
    """
    Worker: получает (zone_id, points_zone).
    Возвращает (zone_id, route_local, length_local).
    route_local — индексы ВНУТРИ points_zone.
    """
    zone_id, points_zone = args
    route, length = snake_zone(points_zone)
    return zone_id, route, length

def parallel_snakes(points, k, use_processes=True):
    """
    Параллельные змейки.
    k зон, каждая — своя змея (в своём процессе, если use_processes=True).
    Потом соединение: конец змейки i → начало змейки i+1.
    Возвращает (route, length, time).
    """
    start = time.time()
    n = len(points)
    if k <= 1:
        route, length = snake_zone(points)
        return route, length, time.time() - start

    zones = _split_grid(points, k)

    # Готовим аргументы для worker'ов
    args = []
    for zone_id, idx_list in zones:
        points_zone = [points[i] for i in idx_list]
        args.append((zone_id, points_zone, idx_list))

    # Запускаем
    if use_processes and len(args) > 1:
        try:
            ctx = mp.get_context('spawn')  # безопасно на Windows
            with ctx.Pool(processes=min(len(args), os.cpu_count() or 1)) as pool:
                results = pool.map(_worker_snake_packed, args)
        except Exception:
            # Fallback — последовательно (если multiprocessing не работает)
            results = [_worker_snake_packed(a) for a in args]
    else:
        results = [_worker_snake_packed(a) for a in args]

    # Соединяем: змейка i → змейка i+1
    final_route = []
    total_length = 0.0
    prev_last_point = None

    # results идут в детерминированном порядке (по cy, cx)
    for zone_id, route_local, length_local, idx_list in results:
        # Переводим локальные индексы в глобальные
        global_route = [idx_list[i] for i in route_local]
        if not global_route:
            continue

        # Соединение: конец предыдущей → начало текущей
        if prev_last_point is not None:
            total_length += _distance(prev_last_point, points[global_route[0]])

        # Внутренняя длина змейки
        total_length += length_local
        final_route.extend(global_route)
        prev_last_point = points[global_route[-1]]

    # Замыкание: конец последней → начало первой
    if len(final_route) > 1:
        total_length += _distance(points[final_route[-1]], points[final_route[0]])

    return final_route, total_length, time.time() - start

def _worker_snake_packed(args):
    """Обёртка: принимает (zone_id, points_zone, idx_list)."""
    zone_id, points_zone, idx_list = args
    route, length = snake_zone(points_zone)
    return zone_id, route, length, idx_list

# ─────────────────────────────────────────────────────────────
# Проверка permutation
# ─────────────────────────────────────────────────────────────

def check_permutation(route, n):
    """Все ли точки обойдены ровно один раз?"""
    if len(route) != n:
        return False
    seen = [False] * n
    for i in route:
        if i < 0 or i >= n or seen[i]:
            return False
        seen[i] = True
    return all(seen)

# ─────────────────────────────────────────────────────────────
# GPU baseline (если есть cupy)
# ─────────────────────────────────────────────────────────────

def gpu_baseline_if_available(n, target):
    """
    Если cupy есть — запускает cp.where как baseline.
    Возвращает (idx, time) или (None, 0) если cupy нет.
    Это НЕ змея. Это линейный поиск на GPU.
    Нужен, чтобы показать: GPU тратит время на копирование.
    """
    try:
        import cupy as cp
    except ImportError:
        return None, 0.0

    try:
        start = time.time()
        data = cp.arange(n, dtype=cp.int64)
        result = cp.where(data == target)[0]
        idx = int(result[0]) if len(result) else None
        cp.cuda.Stream.null.synchronize()
        elapsed = time.time() - start
        return idx, elapsed
    except Exception:
        return None, 0.0

# ─────────────────────────────────────────────────────────────
# Основной тест
# ─────────────────────────────────────────────────────────────

def run_test(N, k_list):
    print("=" * 70)
    print(f"🐍 БАТЛ: одна змея vs k змеек. N = {N:,}")
    print("=" * 70)

    # Генерируем точки (детерминированно)
    random.seed(42)
    points = [(random.random() * 100, random.random() * 100) for _ in range(N)]

    # ─── Одна змея ───
    print(f"\n📊 Одна змея (N={N:,}):")
    route_single, length_single, time_single = snake_single(points)
    ok_single = check_permutation(route_single, N)
    print(f"   Время:      {time_single:.3f} сек")
    print(f"   Длина:      {length_single:.1f} (для справки)")
    print(f"   Permutation: {'✅' if ok_single else '❌'}")

    # ─── GPU baseline (если есть) ───
    gpu_idx, gpu_time = gpu_baseline_if_available(N, N - 1)
    if gpu_idx is not None:
        print(f"\n📊 GPU baseline (cp.where, не змея):")
        print(f"   Время:      {gpu_time:.3f} сек")
        print(f"   Найден:     {gpu_idx}")
        print(f"   Ускорение vs змея: ×{time_single / gpu_time:.1f}" if gpu_time > 0 else "   Ускорение: н/д")
    else:
        print(f"\n📊 GPU baseline: cupy недоступен (это нормально для ветерана)")

    # ─── k змеек ───
    print(f"\n📊 Параллельные змейки:")
    print(f"   {'k':>4} | {'Время':>10} | {'Ускорение':>10} | {'Permutation':>12} | {'Длина':>12} | {'Δ длины':>10}")
    print(f"   {'-'*4}-+-{'-'*10}-+-{'-'*10}-+-{'-'*12}-+-{'-'*12}-+-{'-'*10}")

    results = []
    for k in k_list:
        if k > N:
            continue
        route_k, length_k, time_k = parallel_snakes(points, k, use_processes=True)
        ok_k = check_permutation(route_k, N)
        speedup = time_single / time_k if time_k > 0 else 0
        delta_len = (length_k / length_single - 1) * 100 if length_single > 0 else 0

        print(f"   {k:>4} | {time_k:>10.3f} | {speedup:>10.2f}× | {'✅' if ok_k else '❌':>12} | {length_k:>12.1f} | {delta_len:>+9.1f}%")

        results.append({
            'k': k,
            'time': time_k,
            'speedup': speedup,
            'permutation': ok_k,
            'length': length_k,
            'delta_len': delta_len,
        })

    # ─── Итог ───
    print(f"\n📊 ИТОГ:")
    print(f"   Одна змея: {time_single:.3f} сек, permutation {'✅' if ok_single else '❌'}")
    print(f"   Лучшее ускорение: ×{max((r['speedup'] for r in results), default=1.0):.2f}")
    print(f"   Все permutation: {'✅' if all(r['permutation'] for r in results) else '❌'}")
    print(f"   Среднее Δ длины: {sum(r['delta_len'] for r in results) / max(1, len(results)):+.1f}%")

    return {
        'N': N,
        'single': {'time': time_single, 'length': length_single, 'permutation': ok_single},
        'parallel': results,
        'gpu_baseline': {'time': gpu_time, 'idx': gpu_idx} if gpu_idx is not None else None,
    }

if __name__ == '__main__':
    N = int(sys.argv[1]) if len(sys.argv) > 1 else 100_000
    k_list = [int(x) for x in sys.argv[2].split(',')] if len(sys.argv) > 2 else [1, 2, 4, 8]

    print(f"🖥️  CPU: {os.cpu_count()} ядер")
    try:
        import psutil
        print(f"💾 RAM: {psutil.virtual_memory().total / 1024**3:.1f} GB")
        print(f"💾 Свободно: {psutil.virtual_memory().available / 1024**3:.1f} GB")
    except Exception:
        pass

    try:
        import cupy as cp
        print(f"🎮 GPU: cupy {cp.__version__}")
        try:
            print(f"   Устройство: {cp.cuda.Device(0).name}")
            print(f"   VRAM: {cp.cuda.Device(0).mem_info[1] / 1024**3:.1f} GB")
        except Exception:
            pass
    except ImportError:
        print(f"🎮 GPU: cupy недоступен (ветеран)")

    print()
    run_test(N, k_list)