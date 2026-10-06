# core/tees_tsp_hybrid.py
# 🗺️ Гибридный TSP: old для малых, new для больших

import math
import heapq
import time
from typing import Dict, List, Optional, Tuple


class TSPQubitHybrid:
    """
    🗺️ Гибридный TSP-кубит.
    
    - n <= 1000: old (nearest_neighbor + two_opt)
    - n > 1000: new (heapq + delta-2-opt + matrix)
    - n <= 12: Held-Karp (точное)
    """
    
    # Адаптивный порог: плато ~500-1000
    THRESHOLD_MIN = 500
    THRESHOLD_MAX = 1000
    HELD_KARP_LIMIT = 12  # Точное решение для малых
    
    def __init__(self, qubit_id: str = "Q_hybrid", core_id: int = 0):
        self.id = qubit_id
        self.core_id = core_id
        self.best_route = None
        self.best_distance = float('inf')
        self.tsp_experience = 0
        
        # Для матрицы
        self._cities = None
        self._n = 0
        self._dist = None
    
    # === Предвычисление ===
    
    def _prepare(self, cities):
        n = len(cities)
        if self._cities is cities and self._n == n:
            return
        
        self._cities = cities
        self._n = n
        
        if n <= 2000:
            m = [[0.0] * n for _ in range(n)]
            for i in range(n):
                xi, yi = cities[i]
                row = m[i]
                for j in range(i + 1, n):
                    xj, yj = cities[j]
                    dx = xi - xj
                    dy = yi - yj
                    d = math.sqrt(dx * dx + dy * dy)
                    row[j] = d
                    m[j][i] = d
            self._dist = m
        else:
            self._dist = None
            self._lazy_cache = {}
    
    def _d(self, i, j):
        if self._dist is not None:
            return self._dist[i][j]
        key = (i, j) if i < j else (j, i)
        c = self._lazy_cache.get(key)
        if c is not None:
            return c
        a = self._cities[i]
        b = self._cities[j]
        dx = a[0] - b[0]
        dy = a[1] - b[1]
        d = math.sqrt(dx * dx + dy * dy)
        self._lazy_cache[key] = d
        return d
    
    # === Old ===
    
    def _nearest_neighbor_old(self, cities, start=0):
        n = len(cities)
        route = [start]
        unvisited = set(range(n))
        unvisited.discard(start)
        current = start
        
        while unvisited:
            best_city = min(unvisited, key=lambda c: self._d(current, c))
            route.append(best_city)
            unvisited.discard(best_city)
            current = best_city
        
        return route
    
    def _two_opt_old(self, route, max_iter=50):
        n = len(route)
        if n < 4:
            return route
        
        for _ in range(max_iter):
            improved = False
            for i in range(1, n - 1):
                a = route[i - 1]
                b = route[i]
                d_ab = self._d(a, b)
                for j in range(i + 1, n):
                    c = route[j]
                    d = route[(j + 1) % n]
                    if self._d(a, c) + self._d(b, d) < d_ab + self._d(c, d) - 1e-12:
                        route[i:j + 1] = reversed(route[i:j + 1])
                        improved = True
                        break
                if improved:
                    break
            if not improved:
                break
        
        return route
    
    # === New ===
    
    def _nearest_neighbor_heapq(self, cities, start=0):
        n = len(cities)
        if n < 2:
            return [0] if n == 1 else []
        
        grid_size = max(4, int(math.sqrt(n)))
        
        min_x = min(c[0] for c in cities)
        max_x = max(c[0] for c in cities)
        min_y = min(c[1] for c in cities)
        max_y = max(c[1] for c in cities)
        
        range_x = max(max_x - min_x, 1e-6)
        range_y = max(max_y - min_y, 1e-6)
        cell_w = range_x / grid_size
        cell_h = range_y / grid_size
        cell_min = min(cell_w, cell_h)
        
        def cell_of(i):
            x, y = cities[i]
            cx = min(int((x - min_x) / cell_w), grid_size - 1)
            cy = min(int((y - min_y) / cell_h), grid_size - 1)
            return (max(cx, 0), max(cy, 0))
        
        grid = {}
        for i in range(n):
            key = cell_of(i)
            grid.setdefault(key, []).append(i)
        
        route = [start]
        unvisited = set(range(n))
        unvisited.discard(start)
        current = start
        
        while unvisited:
            cx, cy = cell_of(current)
            heap = []
            visited_cells = set()
            
            for c in grid.get((cx, cy), ()):
                if c in unvisited:
                    heapq.heappush(heap, (self._d(current, c), c))
            visited_cells.add((cx, cy))
            
            ring = 1
            best_city = -1
            
            while ring <= grid_size + 1:
                if heap:
                    min_cell_dist = max(0, ring - 1) * cell_min
                    if heap[0][0] <= min_cell_dist:
                        best_city = heapq.heappop(heap)[1]
                        break
                
                x_lo, x_hi = cx - ring, cx + ring
                y_lo, y_hi = cy - ring, cy + ring
                
                for x in range(x_lo, x_hi + 1):
                    for y in (y_lo, y_hi):
                        key = (x, y)
                        if key in visited_cells:
                            continue
                        visited_cells.add(key)
                        for c in grid.get(key, ()):
                            if c in unvisited:
                                heapq.heappush(heap, (self._d(current, c), c))
                
                for y in range(y_lo + 1, y_hi):
                    for x in (x_lo, x_hi):
                        key = (x, y)
                        if key in visited_cells:
                            continue
                        visited_cells.add(key)
                        for c in grid.get(key, ()):
                            if c in unvisited:
                                heapq.heappush(heap, (self._d(current, c), c))
                
                ring += 1
            
            if best_city == -1:
                best_city = min(unvisited, key=lambda c: self._d(current, c))
            
            route.append(best_city)
            unvisited.discard(best_city)
            current = best_city
        
        return route
    
    def _two_opt_delta(self, route, max_time=2.0):
        n = len(route)
        if n < 4:
            return route
        
        start_time = time.time()
        
        for _ in range(50):
            improved = False
            for i in range(1, n - 1):
                a = route[i - 1]
                b = route[i]
                d_ab = self._d(a, b)
                for j in range(i + 1, n):
                    c = route[j]
                    d = route[(j + 1) % n]
                    if self._d(a, c) + self._d(b, d) < d_ab + self._d(c, d) - 1e-12:
                        route[i:j + 1] = reversed(route[i:j + 1])
                        improved = True
                        break
                if improved:
                    break
            if not improved or time.time() - start_time > max_time:
                break
        
        return route
    
    # === Held-Karp ===
    
    def _held_karp(self, cities):
        n = len(cities)
        if n <= 3:
            route = list(range(n))
            return route, self._route_distance(route)
        
        INF = float('inf')
        size = 1 << n
        dp = [[INF] * n for _ in range(size)]
        parent = [[-1] * n for _ in range(size)]
        dp[1][0] = 0.0
        
        for mask in range(1, size):
            if not (mask & 1):
                continue
            for i in range(n):
                if not (mask & (1 << i)):
                    continue
                cur = dp[mask][i]
                if cur == INF:
                    continue
                for j in range(1, n):
                    if mask & (1 << j):
                        continue
                    new_mask = mask | (1 << j)
                    new_cost = cur + self._d(i, j)
                    if new_cost < dp[new_mask][j]:
                        dp[new_mask][j] = new_cost
                        parent[new_mask][j] = i
        
        full_mask = size - 1
        best_cost = INF
        best_last = -1
        for i in range(1, n):
            cost = dp[full_mask][i] + self._d(i, 0)
            if cost < best_cost:
                best_cost = cost
                best_last = i
        
        route = []
        mask = full_mask
        cur = best_last
        while cur != -1:
            route.append(cur)
            prev = parent[mask][cur]
            mask ^= (1 << cur)
            cur = prev
        route.reverse()
        
        return route, best_cost
    
    # === Утилиты ===
    
    def _route_distance(self, route):
        n = len(route)
        if n < 2:
            return 0.0
        total = 0.0
        prev = route[-1]
        for c in route:
            total += self._d(prev, c)
            prev = c
        return total
    
    # === Главный вход ===
    
    def solve_tsp(self, cities, time_budget=10.0):
        n = len(cities)
        
        if n < 2:
            return ([0] if n == 1 else []), 0.0
        
        self._prepare(cities)
        
        # Точное для малых
        if n <= self.HELD_KARP_LIMIT:
            route, dist = self._held_karp(cities)
        else:
            # Без порогов. Подстройка.
            # Всегда — new (heapq + delta-2-opt).
            # Но с адаптивным временем.
            route = self._nearest_neighbor_heapq(cities)
            
            # Адаптивное время: от N
            adaptive_time = min(5.0, max(0.5, n / 10000.0))
            route = self._two_opt_delta(route, max_time=adaptive_time)
            
            dist = self._route_distance(route)
        
        if dist < self.best_distance:
            self.best_distance = dist
            self.best_route = route.copy()
            self.tsp_experience += 1
        
        return route, dist

    def _get_adaptive_threshold(self):
        """
        Адаптивный порог old/new.
        
        Плавный переход: old → new.
        - n < 500: old (быстро)
        - 500 <= n < 1500: гибрид (old + new)
        - n >= 1500: new (точно)
        """
        return self.THRESHOLD_MAX  