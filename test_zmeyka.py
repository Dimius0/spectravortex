# test_zmeyka.py
# 🐍 Тест змейки: TSP через градиент поля
# v1: ряды по градиенту
# v2: уровни + перпендикуляр (с адаптивными уровнями)
# v3: SHA256-индексы

import hashlib
import math
import random
import time


def _route_distance(route, cities):
    n = len(route)
    if n < 2:
        return 0.0
    total = 0.0
    for k in range(n):
        a = cities[route[k]]
        b = cities[route[(k + 1) % n]]
        dx = a[0] - b[0]
        dy = a[1] - b[1]
        total += math.sqrt(dx * dx + dy * dy)
    return total


def solve_tsp_zmeyka(cities):
    """🐍 v1: ряды по градиенту."""
    n = len(cities)
    if n < 2:
        return list(range(n)), 0.0

    plus = (min(c[0] for c in cities), min(c[1] for c in cities))
    minus = (max(c[0] for c in cities), max(c[1] for c in cities))

    dx = minus[0] - plus[0]
    dy = minus[1] - plus[1]
    norm = math.sqrt(dx * dx + dy * dy) or 1.0
    ux, uy = dx / norm, dy / norm

    grads = []
    for i, (x, y) in enumerate(cities):
        g = (x - plus[0]) * ux + (y - plus[1]) * uy
        grads.append((g, i))
    grads.sort()

    avg_step = norm / max(1, int(math.sqrt(n)))
    rows = []
    current_row = []
    last_g = None
    for g, i in grads:
        if last_g is None or (g - last_g) < avg_step:
            current_row.append(i)
        else:
            rows.append(current_row)
            current_row = [i]
        last_g = g
    if current_row:
        rows.append(current_row)

    route = []
    for r_idx, row in enumerate(rows):
        if r_idx % 2 == 0:
            route.extend(row)
        else:
            route.extend(reversed(row))

    return route, _route_distance(route, cities)


def solve_tsp_zmeyka_v2(cities):
    """🐍 v2.3: фрактальная сетка."""
    n = len(cities)
    if n < 2:
        return list(range(n)), 0.0

    # Границы
    min_x = min(c[0] for c in cities)
    max_x = max(c[0] for c in cities)
    min_y = min(c[1] for c in cities)
    max_y = max(c[1] for c in cities)

    # Размер клетки
    area = (max_x - min_x) * (max_y - min_y) or 1.0
    cell_size = math.sqrt(area / n) or 1.0

    # Сетка
    grid = {}
    for i, (x, y) in enumerate(cities):
        cx = int((x - min_x) / cell_size)
        cy = int((y - min_y) / cell_size)
        grid.setdefault((cx, cy), []).append(i)

    # Обход клеток змейкой
    cells = sorted(grid.keys())  # по (cx, cy)

    # Змейка по cy, потом по cx
    cells_by_row = {}
    for cx, cy in cells:
        cells_by_row.setdefault(cy, []).append(cx)

    route = []
    for r_idx, cy in enumerate(sorted(cells_by_row.keys())):
        cxs = sorted(cells_by_row[cy])
        if r_idx % 2 == 1:
            cxs = list(reversed(cxs))
        for cx in cxs:
            # Внутри клетки — по x+y
            points = grid[(cx, cy)]
            points.sort(key=lambda i: cities[i][0] + cities[i][1])
            route.extend(points)

    return route, _route_distance(route, cities)


def solve_tsp_zmeyka_v3(cities):
    """🐍 v3: SHA256-индексы.

    1. SHA256(coords) → hex.
    2. Сортировка по hex.
    3. Обход.
    """
    n = len(cities)
    if n < 2:
        return list(range(n)), 0.0

    indexed = []
    for i, (x, y) in enumerate(cities):
        key = f"{x:.6f},{y:.6f}".encode()
        h = hashlib.sha256(key).hexdigest()
        indexed.append((h, i))

    indexed.sort()

    route = [i for _, i in indexed]
    return route, _route_distance(route, cities)


def solve_tsp_nn(cities):
    """Nearest Neighbor — для сравнения."""
    n = len(cities)
    if n < 2:
        return list(range(n)), 0.0

    route = [0]
    unvisited = set(range(1, n))
    current = 0
    while unvisited:
        nxt = min(
            unvisited,
            key=lambda c: (cities[current][0] - cities[c][0]) ** 2
            + (cities[current][1] - cities[c][1]) ** 2,
        )
        route.append(nxt)
        unvisited.remove(nxt)
        current = nxt

    return route, _route_distance(route, cities)


def run_test(n_cities, seed=42):
    random.seed(seed)
    cities = [
        (random.random() * 100, random.random() * 100) for _ in range(n_cities)
    ]

    t0 = time.time()
    route_v1, dist_v1 = solve_tsp_zmeyka(cities)
    t_v1 = time.time() - t0

    t0 = time.time()
    route_v2, dist_v2 = solve_tsp_zmeyka_v2(cities)
    t_v2 = time.time() - t0

    t0 = time.time()
    route_v3, dist_v3 = solve_tsp_zmeyka_v3(cities)
    t_v3 = time.time() - t0

    t0 = time.time()
    route_n, dist_n = solve_tsp_nn(cities)
    t_n = time.time() - t0

    print(
        f"N={n_cities:>7}: "
        f"v1: {t_v1:>7.4f} сек, ×{dist_v1/dist_n:.2f} | "
        f"v2: {t_v2:>7.4f} сек, ×{dist_v2/dist_n:.2f} | "
        f"v3: {t_v3:>7.4f} сек, ×{dist_v3/dist_n:.2f} | "
        f"NN: {t_n:>7.4f} сек, dist={dist_n:>12.2f}"
    )


if __name__ == "__main__":
    print("=" * 140)
    print("🐍 Змея v2: только змея, для всех N")
    print("=" * 140)

    for n in [10, 100, 1000, 10000, 100000, 500000, 1000000]:
        random.seed(42)
        cities = [(random.random() * 100, random.random() * 100) for _ in range(n)]

        t0 = time.time()
        route_v2, dist_v2 = solve_tsp_zmeyka_v2(cities)
        t_v2 = time.time() - t0

        print(
            f"N={n:>9}: "
            f"v2: {t_v2:>8.3f} сек, dist={dist_v2:>14.2f} | "
            f"dist/N = {dist_v2/n:.4f}"
        )

    print("=" * 140)