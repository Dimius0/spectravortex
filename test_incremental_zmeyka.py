# test_incremental_zmeyka.py
# 🐍 Тест: потоковая змея (incremental_zmeyka) — add/remove/order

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


def run():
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


if __name__ == "__main__":
    run()