# tees_cluster_v2.py
# ⚛️ TEES-кластер v2.4: кубиты-специалисты + батчинг + адаптивность + Emergent Field Cascade + очередь ожидания
#
# Патч v2.1:
#   - Qubit.task_history / avg_time ограничены (MAX_TASK_TYPES)
#   - TSPQubit.best_route — опционально (store_best_route=False)
#   - QuantumTSPQubit.q_population — очищается в finally
#   - solve_tsp_parallel — исправлен offset (накопительный)
#   - AdaptiveAgents.history → deque(maxlen=1000)
#   - LRUCache — ограничение размера значения (max_value_size)
#
# Патч v2.2 (только фиксы утечек):
#   - grover_search_parallel: партиции как (start, end), срез внутри потока
#   - solve_tsp_massive_parallel: результаты не копятся, склейка на лету
#   - solve_tsp_massive_parallel: правильный выбор кубита
#   - QuantumTSPQubit.solve_tsp_qiea: population очищается в finally
#   - LRUCache.clear(): сбрасывает hits/misses
#   - TSPQubit._two_opt: меньше копий списка
#   - Явный gc.collect() после тяжёлых блоков
#
# Патч v2.3 (Emergent Field Cascade):
#   - Qubit.busy / busy_since / busy_lock — флажок занятости
#   - Qubit._acquire_busy / _release_busy
#   - Qubit.get_specialty_score учитывает busy (штраф 0.01)
#   - TSPQubit.solve_tsp защищён acquire/release
#   - QuantumTSPQubit.solve_tsp_qiea защищён acquire/release
#
# Патч v2.4 (Игнорирование вместо штрафа + очередь ожидания):
#   - Qubit.is_available() — занятые вне поля выбора
#   - Qubit.get_specialty_score() — без штрафа 0.01, занятые не получают score
#   - TeesCluster.solve_tsp() — ждёт свободного кубита с timeout
#   - TeesCluster.solve_tsp_parallel() — то же поведение
#   - TeesCluster.solve_tsp_massive_parallel() — то же поведение
#   - В ответе solve_tsp появилось поле 'waited' (секунды ожидания)
#   - В ответе solve_tsp появилось поле 'fallback' (если timeout истёк)
#   - В get_stats появилось поле 'waiting_tasks'
#
# Принцип: не штраф, а игнорирование. Занятый кубит — вне поля выбора.
# Если все заняты — ждём свободного. Timeout — страховка от зависания.

import gc
import hashlib
import math
import os
import threading
import time
from collections import OrderedDict, deque
from typing import Dict, List, Any, Optional, Tuple

# Опциональные зависимости
try:
    import psutil
    PSUTIL_AVAILABLE = True
except ImportError:
    PSUTIL_AVAILABLE = False

try:
    from numba import jit, prange
    NUMBA_AVAILABLE = True
except ImportError:
    NUMBA_AVAILABLE = False
    def jit(*args, **kwargs):
        def decorator(func):
            return func
        return decorator
    prange = range


# ═══════════════════════════════════════════════════════════════
# Константы
# ═══════════════════════════════════════════════════════════════

MAX_TASK_TYPES = 50          # максимум типов задач в истории кубита
MAX_ROUTE_CACHE_ENTRY = 100  # максимум городов в одном кэшируемом маршруте
BUSY_TIMEOUT = 5.0           # таймаут ожидания свободного кубита (внутри кубита)
SOLVE_TIMEOUT = 30.0         # 🔧 v2.4: таймаут ожидания свободного кубита в кластере


# ═══════════════════════════════════════════════════════════════
# LRU-кэш
# ═══════════════════════════════════════════════════════════════

class LRUCache:
    """LRU-кэш с ограничением размера."""

    def __init__(self, max_size: int = 1000, max_value_size: Optional[int] = None):
        self.cache = OrderedDict()
        self.max_size = max_size
        self.max_value_size = max_value_size
        self.hits = 0
        self.misses = 0

    def get(self, key: Any) -> Optional[Any]:
        if key in self.cache:
            self.cache.move_to_end(key)
            self.hits += 1
            return self.cache[key]
        self.misses += 1
        return None

    def put(self, key: Any, value: Any):
        if self.max_value_size is not None:
            try:
                if len(value) > self.max_value_size:
                    return
            except TypeError:
                pass
        if key in self.cache:
            self.cache.move_to_end(key)
        else:
            if len(self.cache) >= self.max_size:
                self.cache.popitem(last=False)
        self.cache[key] = value

    def clear(self):
        self.cache.clear()
        self.hits = 0
        self.misses = 0

    def __len__(self):
        return len(self.cache)


# ═══════════════════════════════════════════════════════════════
# Утилиты
# ═══════════════════════════════════════════════════════════════

def calculate_optimal_batch_size(max_points: int = 50000, min_points: int = 100) -> int:
    if PSUTIL_AVAILABLE:
        available_gb = psutil.virtual_memory().available / 1e9
        max_by_memory = int((available_gb * 0.5) / 100)
        batch_size = min(max_by_memory, max_points)
    else:
        batch_size = max_points
    batch_size = max(batch_size, min_points)
    return batch_size


# ═══════════════════════════════════════════════════════════════
# Qubit (базовый)
# ═══════════════════════════════════════════════════════════════

class Qubit:
    """
    ⚛️ Кубит — лёгкая вычислительная единица.
    🌀 v2.3: флажок занятости (busy).
    🌀 v2.4: is_available() — занятые вне поля выбора.
    """

    def __init__(self, qubit_id: str, core_id: int):
        self.id = qubit_id
        self.core_id = core_id
        self.active = True
        self.coherence = 1.0
        self.tasks_completed = 0
        self.last_task_time = None
        self.created_at = time.time()

        self.task_history: Dict[str, int] = {}
        self.avg_time: Dict[str, float] = {}

        self.lock = threading.Lock()

        # 🔧 v2.3: флажок занятости
        self.busy = False
        self.busy_since = None
        self.busy_lock = threading.Lock()

    def is_available(self, task_type: str = '') -> bool:
        """
        🌀 v2.4: доступен ли кубит для задачи данного типа?
        Не «штраф», а «присутствие в поле выбора».
        """
        if not self.active:
            return False
        if self.busy:
            return False  # вне поля выбора
        return True

    def compute(self, task: Dict[str, Any]) -> Optional[str]:
        if not self.active:
            return None

        task_type = task.get('type', '')
        task_data = task.get('data', '')

        start_time = time.time()
        result = None

        if task_type == 'sha256':
            result = hashlib.sha256(task_data.encode()).hexdigest()
        elif task_type == 'md5':
            result = hashlib.md5(task_data.encode()).hexdigest()
        elif task_type == 'tsp':
            cities = task.get('cities', [])
            if hasattr(self, 'solve_tsp'):
                route, distance = self.solve_tsp(cities)
                result = f"distance={distance:.2f}"
            else:
                result = None

        elapsed = time.time() - start_time

        with self.lock:
            if result:
                self.tasks_completed += 1
                self.last_task_time = time.time()

                if task_type in self.task_history or len(self.task_history) < MAX_TASK_TYPES:
                    self.task_history[task_type] = self.task_history.get(task_type, 0) + 1

                if task_type in self.avg_time or len(self.avg_time) < MAX_TASK_TYPES:
                    if task_type in self.avg_time:
                        self.avg_time[task_type] = 0.8 * self.avg_time[task_type] + 0.2 * elapsed
                    else:
                        self.avg_time[task_type] = elapsed

        return result

    def get_specialty_score(self, task_type: str) -> float:
        """
        🌀 v2.4: убран штраф 0.01. Занятые не получают score.
        Вызывающий должен сначала проверить is_available().
        Если занят — возвращаем 0.0 (не выбирать).
        """
        with self.lock:
            if self.busy:
                return 0.0  # вне поля выбора

            count = self.task_history.get(task_type, 0)
            avg = self.avg_time.get(task_type, 0)

        if count == 0:
            return 0.0

        speed_score = 1.0 / (1.0 + avg) if avg > 0 else 1.0
        return count * 0.7 + speed_score * 0.3

    def get_stats(self) -> Dict[str, Any]:
        with self.lock:
            return {
                'id': self.id,
                'core': self.core_id,
                'active': self.active,
                'coherence': self.coherence,
                'tasks_completed': self.tasks_completed,
                'specialties': dict(self.task_history),
                'age': time.time() - self.created_at,
                'busy': self.busy,
            }

    # ═══════════════════════════════════════════════════════════
    # 🌀 v2.3: занятость кубита
    # ═══════════════════════════════════════════════════════════

    def _acquire_busy(self, wait: bool = False, timeout: float = BUSY_TIMEOUT) -> bool:
        if wait:
            acquired = self.busy_lock.acquire(timeout=timeout)
        else:
            acquired = self.busy_lock.acquire(blocking=False)

        if acquired:
            self.busy = True
            self.busy_since = time.time()
        return acquired

    def _release_busy(self):
        self.busy = False
        self.busy_since = None
        try:
            self.busy_lock.release()
        except RuntimeError:
            pass


# ═══════════════════════════════════════════════════════════════
# TSPQubit
# ═══════════════════════════════════════════════════════════════

class TSPQubit(Qubit):
    """
    🗺️ Кубит-коммивояжёр.
    """

    def __init__(self, qubit_id: str, core_id: int, store_best_route: bool = False):
        super().__init__(qubit_id, core_id)
        self.best_route = None
        self.best_distance = float('inf')
        self.tsp_experience = 0
        self.store_best_route = store_best_route

    def solve_tsp(self, cities: List[Tuple[float, float]]) -> Tuple[List[int], float]:
        if not cities or len(cities) < 2:
            return [], 0.0

        if not self._acquire_busy(wait=True, timeout=BUSY_TIMEOUT):
            nn_route = self._nearest_neighbor(cities)
            return nn_route, self._calculate_distance(nn_route, cities)

        try:
            n = len(cities)

            if n > 100:
                route = self._nearest_neighbor_fast(cities)
                distance = self._calculate_distance(route, cities)
            elif n > 20:
                route = self._nearest_neighbor(cities)
                distance = self._calculate_distance(route, cities)
            else:
                route = self._nearest_neighbor(cities)
                route = self._two_opt(route, cities)
                distance = self._calculate_distance(route, cities)

            if distance < self.best_distance:
                self.best_distance = distance
                if self.store_best_route:
                    self.best_route = route.copy()
                self.tsp_experience += 1

            return route, distance
        finally:
            self._release_busy()

    def solve_tsp_batch(self, groups: List[List[Tuple[float, float]]]) -> List[Tuple[List[int], float]]:
        results = []
        for group in groups:
            if len(group) < 2:
                results.append(([], 0.0))
                continue
            results.append(self.solve_tsp(group))
        return results

    def _nearest_neighbor(self, cities: List[Tuple[float, float]]) -> List[int]:
        n = len(cities)
        unvisited = set(range(1, n))
        route = [0]
        current = 0

        while unvisited:
            next_city = min(unvisited, key=lambda c: self._distance(cities[current], cities[c]))
            route.append(next_city)
            unvisited.remove(next_city)
            current = next_city

        return route

    def _nearest_neighbor_fast(self, cities: List[Tuple[float, float]], grid_size: int = 100) -> List[int]:
        n = len(cities)
        if n < 2:
            return [0] if n == 1 else []

        min_x = min(c[0] for c in cities)
        max_x = max(c[0] for c in cities)
        min_y = min(c[1] for c in cities)
        max_y = max(c[1] for c in cities)

        range_x = max(max_x - min_x, 0.001)
        range_y = max(max_y - min_y, 0.001)

        cell_size_x = range_x / grid_size
        cell_size_y = range_y / grid_size

        grid: Dict[Tuple[int, int], List[int]] = {}

        for i, (x, y) in enumerate(cities):
            cell_x = min(int((x - min_x) / cell_size_x), grid_size - 1)
            cell_y = min(int((y - min_y) / cell_size_y), grid_size - 1)
            key = (cell_x, cell_y)
            if key not in grid:
                grid[key] = []
            grid[key].append(i)

        route = [0]
        unvisited = set(range(1, n))
        current = 0

        while unvisited:
            cx, cy = cities[current]
            cell_x = min(int((cx - min_x) / cell_size_x), grid_size - 1)
            cell_y = min(int((cy - min_y) / cell_size_y), grid_size - 1)

            best_city = None
            best_dist = float('inf')

            radius = 1
            while best_city is None and radius < grid_size:
                for dx in range(-radius, radius + 1):
                    for dy in range(-radius, radius + 1):
                        key = (cell_x + dx, cell_y + dy)
                        if key in grid:
                            for c in grid[key]:
                                if c in unvisited:
                                    d = self._distance(cities[current], cities[c])
                                    if d < best_dist:
                                        best_dist = d
                                        best_city = c
                radius += 1

            if best_city is None:
                for c in unvisited:
                    d = self._distance(cities[current], cities[c])
                    if d < best_dist:
                        best_dist = d
                        best_city = c

            route.append(best_city)
            unvisited.remove(best_city)
            current = best_city

        grid.clear()
        del grid
        unvisited.clear()
        del unvisited

        return route

    def _two_opt(self, route: List[int], cities: List[Tuple[float, float]]) -> List[int]:
        improved = True
        best_route = route.copy()
        best_distance = self._calculate_distance(best_route, cities)

        while improved:
            improved = False

            for i in range(1, len(best_route) - 2):
                for j in range(i + 1, len(best_route)):
                    if j - i == 1:
                        continue

                    candidate = best_route[:i]
                    candidate.extend(reversed(best_route[i:j + 1]))
                    candidate.extend(best_route[j + 1:])

                    new_distance = self._calculate_distance(candidate, cities)

                    if new_distance < best_distance:
                        best_route = candidate
                        best_distance = new_distance
                        improved = True
                        break
                    del candidate

                if improved:
                    break

        return best_route

    def _calculate_distance(self, route: List[int], cities: List[Tuple[float, float]]) -> float:
        total = 0.0
        for i in range(len(route)):
            city_a = cities[route[i]]
            city_b = cities[route[(i + 1) % len(route)]]
            total += self._distance(city_a, city_b)
        return total

    def _distance(self, a: Tuple[float, float], b: Tuple[float, float]) -> float:
        dx = a[0] - b[0]
        dy = a[1] - b[1]
        return math.sqrt(dx * dx + dy * dy)


# ═══════════════════════════════════════════════════════════════
# QuantumTSPQubit
# ═══════════════════════════════════════════════════════════════

class QuantumTSPQubit(TSPQubit):
    """
    🗺️ Квантово-вдохновлённый TSP-кубит.
    """

    def __init__(self, qubit_id: str, core_id: int, store_best_route: bool = False):
        super().__init__(qubit_id, core_id, store_best_route)
        self.q_population = []
        self.q_experience = 0

    def _init_q_population(self, n: int):
        import math
        # 🔧 v2.8.3: защита от OOM
        if n > 50:
            self.q_population = []
            return
        self.q_population = [
            [(1.0 / math.sqrt(2), 1.0 / math.sqrt(2)) for _ in range(n)]
            for _ in range(n)
        ]

    def _measure(self, q_bit: Tuple[float, float], index: int = 0, generation: int = 0) -> int:
        alpha, beta = q_bit
        p0 = alpha ** 2
        threshold = 0.5 + 0.1 * math.sin(index + generation)
        return 0 if p0 > threshold else 1

    def _rotate(self, q_bit: Tuple[float, float], target_bit: int, delta_theta: float) -> Tuple[float, float]:
        import math
        alpha, beta = q_bit

        if target_bit == 1:
            sign = 1 if alpha * beta > 0 else -1
        else:
            sign = -1 if alpha * beta > 0 else 1

        theta = sign * delta_theta
        cos_t = math.cos(theta)
        sin_t = math.sin(theta)

        new_alpha = alpha * cos_t - beta * sin_t
        new_beta = alpha * sin_t + beta * cos_t

        norm = math.sqrt(new_alpha ** 2 + new_beta ** 2)
        if norm > 1e-10:
            new_alpha /= norm
            new_beta /= norm

        return (new_alpha, new_beta)

    def solve_tsp_qiea(self, cities: List[Tuple[float, float]],
                       generations: int = 50,
                       population_size: int = 20) -> Tuple[List[int], float]:
        n = len(cities)

        if n < 2:
            return [], 0.0

        if not self._acquire_busy(wait=True, timeout=BUSY_TIMEOUT):
            nn_route = self._nearest_neighbor(cities)
            return nn_route, self._calculate_distance(nn_route, cities)

        try:
            self._init_q_population(n)

            best_route = None
            best_distance = float('inf')

            population = []
            try:
                for gen in range(generations):
                    population = []
                    for _ in range(population_size):
                        route = []
                        for i in range(n):
                            bit = self._measure(self.q_population[0][i], i, gen)
                            route.append(bit)

                        visited = [i for i, b in enumerate(route) if b == 1]
                        if len(visited) < 2:
                            visited = list(range(min(2, n)))

                        remaining = [i for i in range(n) if i not in visited]
                        full_route = visited + remaining

                        seen = set()
                        clean_route = []
                        for c in full_route:
                            if c not in seen:
                                seen.add(c)
                                clean_route.append(c)

                        for c in range(n):
                            if c not in seen:
                                clean_route.append(c)

                        dist = self._calculate_distance(clean_route, cities)
                        population.append((clean_route, dist))

                    population.sort(key=lambda x: x[1])

                    if population[0][1] < best_distance:
                        best_distance = population[0][1]
                        best_route = population[0][0].copy()

                    best_individual = population[0][0]
                    delta_theta = 0.05 * (1.0 - gen / generations)

                    for i in range(n):
                        target = 1 if i in best_individual[:n//2] else 0

                        for j in range(n):
                            self.q_population[j][i] = self._rotate(
                                self.q_population[j][i],
                                target,
                                delta_theta
                            )

                    del population
                    population = []

                self.q_experience += 1

                if best_route is None:
                    nn_route = self._nearest_neighbor(cities)
                    return nn_route, self._calculate_distance(nn_route, cities)

                return best_route, best_distance
            finally:
                self.q_population = []
                population = []
                gc.collect()
        finally:
            self._release_busy()

    def solve_tsp(self, cities: List[Tuple[float, float]]) -> Tuple[List[int], float]:
        n = len(cities)

        if n < 3:
            return super().solve_tsp(cities)

        if n <= 10:
            qiea_route, qiea_dist = self.solve_tsp_qiea(
                cities, generations=50, population_size=15
            )
            classic_route = self._nearest_neighbor(cities)
            classic_dist = self._calculate_distance(classic_route, cities)
            if qiea_dist < classic_dist:
                best_route = qiea_route
                best_dist = qiea_dist
            else:
                best_route = classic_route
                best_dist = classic_dist
            best_route = self._two_opt(best_route, cities)
            best_dist = self._calculate_distance(best_route, cities)
            return best_route, best_dist
        else:
            return super().solve_tsp(cities)


# ═══════════════════════════════════════════════════════════════
# GroverQubit
# ═══════════════════════════════════════════════════════════════

class GroverQubit(Qubit):
    """
    🔍 Кубит Гровера.
    """

    def __init__(self, qubit_id: str, core_id: int):
        super().__init__(qubit_id, core_id)
        self.search_count = 0
        self.found_count = 0

    def search(self, data, target):
        # 🔧 v2.8.3: busy — защита от гонки
        if not self._acquire_busy(wait=False):
            return None

        try:
            self.search_count += 1

            n = len(data)
            if n == 0:
                return None

            if n < 1000:
                for i, item in enumerate(data):
                    if item == target:
                        self.found_count += 1
                        return i
                return None

            try:
                import numpy as np
            except ImportError:
                for i, item in enumerate(data):
                    if item == target:
                        self.found_count += 1
                        return i
                return None

            if isinstance(target, (int, float)) and abs(target) > 16_000_000:
                dtype = np.float64
            else:
                dtype = np.float32

            data_is_own = False
            if isinstance(data, np.ndarray):
                if data.dtype == dtype:
                    data_arr = data
                else:
                    data_arr = data.astype(dtype, copy=True)
                    data_is_own = True
            else:
                data_arr = np.asarray(data, dtype=dtype)
                data_is_own = True

            try:
                if isinstance(target, (int, float)):
                    if n < 10_000_000:
                        diff = np.abs(data_arr - target)
                        try:
                            idx = int(np.argmin(diff))
                            if diff[idx] < 1e-6:
                                self.found_count += 1
                                return idx
                            return None
                        finally:
                            del diff
                    else:
                        # 🔧 v2.9.2: блочное вычитание — без БПФ
                        # БПФ даёт 6 массивов по n × 8 байт = OOM
                        # Блочное: 1 массив по block_size × 8 байт
                        block_size = 1_000_000
                        best_idx = None
                        best_diff = float('inf')
                        for start in range(0, n, block_size):
                            end = min(start + block_size, n)
                            block = data_arr[start:end]
                            try:
                                diff = np.abs(block - target)
                                try:
                                    local_idx = int(np.argmin(diff))
                                    local_diff = float(diff[local_idx])
                                    if local_diff < best_diff:
                                        best_diff = local_diff
                                        best_idx = start + local_idx
                                        if best_diff < 1e-6:
                                            self.found_count += 1
                                            return best_idx
                                finally:
                                    del diff
                            finally:
                                del block
                        if best_diff < 1e-6:
                            self.found_count += 1
                            return best_idx
                        return None

                # Фрагмент
                target_arr = np.asarray(target, dtype=dtype)
                m = len(target_arr)
                if m > n:
                    return None

                if n < 10_000_000:
                    for i in range(n - m + 1):
                        if np.allclose(data_arr[i:i+m], target_arr):
                            self.found_count += 1
                            return i
                    return None
                else:
                    # 🔧 v2.9.2: БПФ по блокам
                    block_size = 5_000_000
                    best_idx = None
                    best_val = -float('inf')
                    target_padded = np.zeros(block_size, dtype=dtype)
                    target_padded[0] = target
                    f_target = np.fft.fft(target_padded)
                    try:
                        for start in range(0, n, block_size):
                            end = min(start + block_size, n)
                            block = data_arr[start:end]
                            try:
                                # Дополняем до block_size
                                if len(block) < block_size:
                                    padded = np.zeros(block_size, dtype=dtype)
                                    padded[:len(block)] = block
                                else:
                                    padded = block
                                f_block = np.fft.fft(padded)
                                try:
                                    cross = f_block * np.conj(f_target)
                                    try:
                                        corr = np.fft.ifft(cross).real
                                        idx = int(np.argmax(corr))
                                        val = float(corr[idx])
                                        del corr
                                        if val > best_val:
                                            best_val = val
                                            best_idx = start + idx
                                            if best_idx + 1 <= n and np.allclose(data_arr[best_idx:best_idx+1], target):
                                                self.found_count += 1
                                                return best_idx
                                    finally:
                                        del cross
                                finally:
                                    del f_block
                            finally:
                                del block
                    finally:
                        del f_target
                        del target_padded
                    if best_idx is not None and np.allclose(data_arr[best_idx:best_idx+1], target):
                        self.found_count += 1
                        return best_idx
                    return None
            finally:
                if data_is_own and 'data_arr' in locals():
                    del data_arr
        finally:
            self._release_busy()

    def search_many(self, data: List[Any], targets: List[Any]) -> Dict[Any, int]:
        self.search_count += 1
        results = {}
        targets_set = set(targets)

        for i, item in enumerate(data):
            if item in targets_set:
                results[item] = i
                targets_set.remove(item)
                if not targets_set:
                    break

        if results:
            self.found_count += len(results)

        return results

    def search_resonance(self, data: List[Any], target: Any) -> Optional[int]:
        self.search_count += 1

        if not data:
            return None

        candidates = []
        for i, item in enumerate(data):
            r = self._resonance(item, target)
            amplitude = r * self.coherence
            candidates.append((i, amplitude, r))

        if not candidates:
            return None

        max_amplitude = max(a for _, a, _ in candidates)

        if max_amplitude <= 0.0:
            return None

        threshold = max_amplitude * self.coherence

        for i, amplitude, r in candidates:
            if amplitude >= threshold:
                self.found_count += 1
                return i

        return None

    def _resonance(self, a: Any, b: Any) -> float:
        if a == b:
            return 1.0

        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return 1.0 / (1.0 + abs(a - b))

        if isinstance(a, str) and isinstance(b, str):
            common = set(a) & set(b)
            total = set(a) | set(b)
            return len(common) / len(total) if total else 0.0

        return 0.0

# ═══════════════════════════════════════════════════════════════
# UniversalQubit — все методы в одном
# ═══════════════════════════════════════════════════════════════

class UniversalQubit(QuantumTSPQubit, GroverQubit):
    """
    🌐 Универсальный кубит — все методы.
    
    EFC: поле + флажки + каскад.
    Специализация — через task_history.
    Не через класс.
    
    Наследует:
    - QuantumTSPQubit → solve_tsp, solve_tsp_qiea
    - GroverQubit → search, search_many, search_resonance
    - Qubit → compute, get_specialty_score, busy
    """

    def __init__(self, qubit_id: str, core_id: int, store_best_route: bool = False):
        # MRO: UniversalQubit → QuantumTSPQubit → TSPQubit → GroverQubit → Qubit
        QuantumTSPQubit.__init__(self, qubit_id, core_id, store_best_route)
        # GroverQubit.__init__ уже вызван через super() в TSPQubit
        # Но: TSPQubit.__init__ → super() → GroverQubit.__init__ → super() → Qubit.__init__
        # Проверим: если search_count нет — добавим
        if not hasattr(self, 'search_count'):
            self.search_count = 0
            self.found_count = 0        

# ═══════════════════════════════════════════════════════════════
# AdaptiveAgents
# ═══════════════════════════════════════════════════════════════

class AdaptiveAgents:
    """🧠 Адаптивный автомат."""

    def __init__(self, cluster):
        self.cluster = cluster
        self.history = deque(maxlen=1000)

    def get_optimal_percent(self, n_cities, current_coh=1.0):
        similar = []
        for h in self.history:
            if abs(h['n_cities'] - n_cities) < n_cities * 0.2:
                similar.append(h)

        if similar:
            best = min(similar, key=lambda h: h['time'])
            base_percent = best['percent']
        else:
            base_percent = 14

        if current_coh < 0.9:
            base_percent = max(5, int(base_percent * 0.5))
        elif current_coh > 0.99:
            base_percent = min(100, int(base_percent * 1.2))

        return base_percent

    def record(self, n_cities, percent, elapsed):
        self.history.append({
            'n_cities': n_cities,
            'percent': percent,
            'time': elapsed
        })

    def get_stats(self):
        if not self.history:
            return {'experiments': 0, 'best_percent': 0, 'best_time': 0, 'avg_time': 0}

        best = min(self.history, key=lambda h: h['time'])
        avg_time = sum(h['time'] for h in self.history) / len(self.history)

        return {
            'experiments': len(self.history),
            'best_percent': best['percent'],
            'best_time': best['time'],
            'avg_time': avg_time
        }


# ═══════════════════════════════════════════════════════════════
# TeesCluster v2.4
# ═══════════════════════════════════════════════════════════════

class TeesCluster:
    """
    ⚛️ TEES-кластер v2.4 — игнорирование вместо штрафа + очередь ожидания.
    """

    QUBITS_PER_CORE = 500000
    MAX_GROUP_SIZE = 5000

    def __init__(self, beacon=None, cores: Optional[int] = None, qubits_per_core: Optional[int] = None,
                 store_best_route: bool = False):
        if qubits_per_core is not None:
            self.QUBITS_PER_CORE = qubits_per_core

        self.beacon = beacon
        self.cores = cores or os.cpu_count() or 1
        self.total_qubits = self.cores * self.QUBITS_PER_CORE

        self.qubits: List[Qubit] = []
        self.lock = threading.Lock()

        self.tsp_qubits: List[TSPQubit] = []
        self.grover_qubits: List[GroverQubit] = []

        self.store_best_route = store_best_route

        self._init_qubits()

        self.tasks_total = 0
        self.tasks_successful = 0
        self.created_at = time.time()

        self.adaptive = AdaptiveAgents(self)

        self.result_cache: Dict[str, Any] = {}
        self.MAX_CACHE_SIZE = 1000

        self.optimal_batch_size = calculate_optimal_batch_size()
        self.gc_interval = 5

        self.route_cache = LRUCache(max_size=1000, max_value_size=MAX_ROUTE_CACHE_ENTRY)

        # 🔧 v2.4: счётчики ожидания
        self.waiting_tasks = 0       # сколько задач сейчас в ожидании
        self.wait_events = 0         # сколько раз задача ждала свободного кубита
        self.waiting_lock = threading.Lock()

    def _init_qubits(self):
        qubit_index = 0

        for core_id in range(self.cores):
            for i in range(self.QUBITS_PER_CORE):
                qubit_id = f"Q{core_id:02d}_{i:03d}"

                # 🌐 v2.9: все кубиты — универсальные
                # Специализация — через task_history, не через класс
                qubit = UniversalQubit(qubit_id, core_id, store_best_route=self.store_best_route)
                self.tsp_qubits.append(qubit)
                self.grover_qubits.append(qubit)

                self.qubits.append(qubit)
                qubit_index += 1

    def compute(self, task: Dict[str, Any]) -> List[Optional[str]]:
        with self.lock:
            self.tasks_total += 1

            for i in range(len(self.qubits)):
                idx = (self.tasks_total + i) % len(self.qubits)
                qubit = self.qubits[idx]
                if qubit.active:
                    break
            else:
                return [None]

        result = qubit.compute(task)

        if result:
            with self.lock:
                self.tasks_successful += 1

        return [result]

    def compute_many(self, tasks: List[Dict[str, Any]]) -> List[Optional[str]]:
        results = []
        task_index = 0
        total_tasks = len(tasks)

        while task_index < total_tasks:
            with self.lock:
                qubit = self.qubits[(self.tasks_total + task_index) % len(self.qubits)]

            result = qubit.compute(tasks[task_index])
            results.append(result)
            task_index += 1

        return results

    def compute_parallel(self, tasks: List[Dict[str, Any]]) -> List[Optional[str]]:
        results = [None] * len(tasks)
        tasks_per_core = math.ceil(len(tasks) / self.cores)

        def worker(core_id: int):
            start_idx = core_id * tasks_per_core
            end_idx = min(start_idx + tasks_per_core, len(tasks))

            for i in range(start_idx, end_idx):
                qubit = self.qubits[(self.tasks_total + i) % len(self.qubits)]
                results[i] = qubit.compute(tasks[i])

        threads = []
        for core_id in range(min(self.cores, len(tasks))):
            t = threading.Thread(target=worker, args=(core_id,), daemon=True)
            threads.append(t)
            t.start()

        for t in threads:
            t.join()

        threads.clear()
        del threads

        return results

    # ═══════════════════════════════════════════════════════════
    # 🌀 v2.4: solve_tsp с очередью ожидания
    # ═══════════════════════════════════════════════════════════

    def solve_tsp(self, cities: List[Tuple[float, float]], timeout: float = SOLVE_TIMEOUT) -> Dict[str, Any]:
        """
        🌀 v2.4: решает TSP, используя только СВОБОДНЫЕ кубиты.
        Если все заняты — ждёт свободного с timeout.
        Если timeout истёк — fallback на первый кубит (помечено).
        """
        if not cities or len(cities) < 2:
            return {'route': [], 'distance': 0.0, 'qubit': None, 'waited': 0.0, 'fallback': False}

        deadline = time.time() + timeout
        start_wait = time.time()
        waited = 0.0
        wait_count = 0

        while time.time() < deadline:
            # 🧘 v2.8: первый свободный — O(1) в среднем
            for qubit in self.tsp_qubits:
                if qubit.is_available('tsp'):
                    route, distance = qubit.solve_tsp(cities)
                    waited = time.time() - start_wait
                    return {
                        'route': route,
                        'distance': distance,
                        'qubit': qubit.id,
                        'waited': round(waited, 4),
                        'fallback': False,
                    }

            # Все заняты — короткая пауза и ещё раз
            wait_count += 1
            time.sleep(0.01)

        # Timeout — fallback на первый кубит
        with self.waiting_lock:
            self.wait_events += 1

        fallback_qubit = self.tsp_qubits[0]
        route, distance = fallback_qubit.solve_tsp(cities)
        waited = time.time() - start_wait
        return {
            'route': route,
            'distance': distance,
            'qubit': fallback_qubit.id,
            'waited': round(waited, 4),
            'fallback': True,  # 🌀 v2.4: помечено, что был timeout
        }

    def solve_tsp_parallel(self, cities: List[Tuple[float, float]], n_partitions: int = 10,
                            timeout: float = SOLVE_TIMEOUT) -> Dict[str, Any]:
        n_cities = len(cities)

        if n_cities <= n_partitions:
            return self.solve_tsp(cities, timeout=timeout)

        partition_size = n_cities // n_partitions
        partitions = []
        partition_sizes = []

        for i in range(n_partitions):
            start = i * partition_size
            end = start + partition_size if i < n_partitions - 1 else n_cities
            partitions.append(cities[start:end])
            partition_sizes.append(end - start)

        results = [None] * len(partitions)

        def solve_partition(idx: int):
            results[idx] = self.solve_tsp(partitions[idx], timeout=timeout)

        threads = []
        for i in range(len(partitions)):
            t = threading.Thread(target=solve_partition, args=(i,), daemon=True)
            threads.append(t)
            t.start()

        for t in threads:
            t.join()

        full_route = []
        total_distance = 0.0
        offset = 0
        total_waited = 0.0
        any_fallback = False

        for i, result in enumerate(results):
            if result is None:
                continue

            total_waited += result.get('waited', 0.0)
            if result.get('fallback'):
                any_fallback = True

            if i > 0 and full_route:
                prev_last = full_route[-1]
                curr_first = result['route'][0] + offset
                transition = math.sqrt(
                    (cities[prev_last][0] - cities[curr_first][0])**2 +
                    (cities[prev_last][1] - cities[curr_first][1])**2
                )
                total_distance += transition

            for city_idx in result['route']:
                full_route.append(city_idx + offset)

            total_distance += result['distance']
            offset += partition_sizes[i]

        if full_route:
            closing = math.sqrt(
                (cities[full_route[-1]][0] - cities[full_route[0]][0])**2 +
                (cities[full_route[-1]][1] - cities[full_route[0]][1])**2
            )
            total_distance += closing

        partitions.clear()
        del partitions
        partition_sizes.clear()
        del partition_sizes
        results.clear()
        del results
        threads.clear()
        del threads
        gc.collect()

        return {
            'route': full_route,
            'distance': total_distance,
            'qubits_used': n_partitions,
            'partitions': n_partitions,
            'waited': round(total_waited, 4),
            'fallback': any_fallback,
        }

    def solve_tsp_massive_parallel(self, cities, agents_percent=100, timeout: float = SOLVE_TIMEOUT):
        """
        🐍 v2.8: TSP через градиент (змея).
        
        Заменяет старый massive_parallel.
        O(n) время. sqrt(N) дистанция.
        """
        n = len(cities)
        if n < 2:
            return {'route': [], 'distance': 0.0, 'agents_used': 0,
                    'waited': 0.0, 'fallback': False}
        
        result = self.solve_tsp_gradient(cities)
        
        return {
            'route': result['route'],
            'distance': result['distance'],
            'agents_used': 1,
            'cities_per_agent': n,
            'n_batches': 1,
            'batch_size': n,
            'waited': 0.0,
            'fallback': False,
        }

    def _simple_tsp(self, cities):
        if len(cities) < 2:
            return [], 0.0

        n = len(cities)
        unvisited = set(range(1, n))
        route = [0]
        current = 0

        while unvisited:
            next_city = min(unvisited,
                          key=lambda c: (cities[current][0] - cities[c][0])**2 +
                                       (cities[current][1] - cities[c][1])**2)
            route.append(next_city)
            unvisited.remove(next_city)
            current = next_city

        dist = 0.0
        for i in range(len(route)):
            a = cities[route[i]]
            b = cities[route[(i+1) % len(route)]]
            dist += math.sqrt((a[0]-b[0])**2 + (a[1]-b[1])**2)

        unvisited.clear()
        del unvisited

        return route, dist

    def solve_tsp_gradient(self, cities):
        """
        🐍 v2.8: TSP через фрактальную сетку (змея).
        
        O(n) время. Дистанция ~ sqrt(N).
        """
        n = len(cities)
        if n < 2:
            return {'route': list(range(n)), 'distance': 0.0,
                    'method': 'gradient', 'n': n}
        
        min_x = min(c[0] for c in cities)
        max_x = max(c[0] for c in cities)
        min_y = min(c[1] for c in cities)
        max_y = max(c[1] for c in cities)
        
        area = (max_x - min_x) * (max_y - min_y) or 1.0
        cell_size = math.sqrt(area / n) or 1.0
        
        grid = {}
        for i, (x, y) in enumerate(cities):
            cx = int((x - min_x) / cell_size)
            cy = int((y - min_y) / cell_size)
            grid.setdefault((cx, cy), []).append(i)
        
        cells_by_row = {}
        for cx, cy in grid.keys():
            cells_by_row.setdefault(cy, []).append(cx)
        
        route = []
        for r_idx, cy in enumerate(sorted(cells_by_row.keys())):
            cxs = sorted(cells_by_row[cy])
            if r_idx % 2 == 1:
                cxs = list(reversed(cxs))
            for cx in cxs:
                points = grid[(cx, cy)]
                points.sort(key=lambda i: cities[i][0] + cities[i][1])
                route.extend(points)
        
        total = 0.0
        for k in range(n):
            a = cities[route[k]]
            b = cities[route[(k + 1) % n]]
            total += math.sqrt((a[0]-b[0])**2 + (a[1]-b[1])**2)
        
        return {'route': route, 'distance': total, 'method': 'gradient', 'n': n}    

    # ═══════════════════════════════════════════════════════════
    # GROVER
    # ═══════════════════════════════════════════════════════════

    def grover_search(self, data: List[Any], target: Any) -> Dict[str, Any]:
        best_qubit = None
        best_score = -1

        for qubit in self.grover_qubits:
            if not qubit.is_available('grover_search'):
                continue
            score = qubit.get_specialty_score('grover_search')
            if score > best_score:
                best_score = score
                best_qubit = qubit

        if best_qubit is None:
            if not self.grover_qubits:
                return {'found': False, 'index': None, 'qubit': None, 'searches': 0}
            best_qubit = self.grover_qubits[0]

        index = best_qubit.search(data, target)

        return {
            'found': index is not None,
            'index': index,
            'qubit': best_qubit.id,
            'searches': best_qubit.search_count
        }

    def grover_search_parallel(self, data: List[Any], target: Any, n_partitions: int = None) -> Dict[str, Any]:
        n_data = len(data)

        if n_data == 0:
            return {'found': False, 'index': None, 'partitions': 0}

        # 🔧 v2.8.2: адаптивный n_partitions по доступной RAM
        if n_partitions is None:
            try:
                import psutil
                available_gb = psutil.virtual_memory().available / (1024 ** 3)
                # ~20 байт на элемент (4 float32 + overhead numpy)
                max_elements_in_ram = int(available_gb * 0.3 * (1024 ** 3) / 20)
                by_memory = max(1, n_data // max(1, max_elements_in_ram) + 1)
                n_partitions = min(
                    len(self.grover_qubits) or 1,
                    self.cores * 10,
                    by_memory,
                )
            except ImportError:
                n_partitions = min(len(self.grover_qubits) or 1, self.cores * 10)

        # 🧘 v2.8.1: защита от нуля
        n_partitions = max(1, n_partitions)
        # 🧘 Не плодим потоков больше, чем данных
        n_partitions = min(n_partitions, n_data)

        if n_data <= n_partitions:
            return self.grover_search(data, target)

        partition_size = n_data // n_partitions

        partitions = []
        for i in range(n_partitions):
            start = i * partition_size
            end = start + partition_size if i < n_partitions - 1 else n_data
            partitions.append((start, end))

        results = [None] * len(partitions)

        def search_partition(idx: int):
            start, end = partitions[idx]
            partition = data[start:end]

            if not self.grover_qubits:
                return

            # 🌐 v2.9: раздача по idx — каждая партиция свой кубит
            qubit = self.grover_qubits[idx % len(self.grover_qubits)]

            local_idx = qubit.search(partition, target)

            if local_idx is not None:
                results[idx] = start + local_idx

            try:
                partition.clear()
            except AttributeError:
                pass
            del partition

        threads = []
        for i in range(len(partitions)):
            t = threading.Thread(target=search_partition, args=(i,), daemon=True)
            threads.append(t)
            t.start()

        for t in threads:
            t.join()

        threads.clear()
        del threads
        partitions.clear()
        del partitions

        found_indices = [idx for idx in results if idx is not None]

        results.clear()
        del results
        gc.collect()

        if found_indices:
            found_index = min(found_indices)
            return {'found': True, 'index': found_index, 'partitions': n_partitions,
                    'candidates': len(found_indices)}

        return {'found': False, 'index': None, 'partitions': n_partitions}

    # ═══════════════════════════════════════════════════════════
    # BENCHMARKS
    # ═══════════════════════════════════════════════════════════

    def benchmark_sha256(self, count: int = 1000) -> Dict[str, Any]:
        tasks = [{'type': 'sha256', 'data': f"TEES benchmark {i}"} for i in range(count)]

        start_time = time.time()
        results = self.compute_many(tasks)
        elapsed = time.time() - start_time

        successful = sum(1 for r in results if r)

        results.clear()
        del results
        tasks.clear()
        del tasks
        gc.collect()

        tasks_per_sec = successful / elapsed if elapsed > 0 else 0

        return {
            'tasks': successful,
            'elapsed': elapsed,
            'tasks_per_sec': tasks_per_sec,
            'total_qubits': self.total_qubits,
            'success_rate': successful / count if count > 0 else 0
        }

    def benchmark_tsp(self, n_cities: int = 50) -> Dict[str, Any]:
        import random
        random.seed(42)

        cities = [(random.random() * 100, random.random() * 100) for _ in range(n_cities)]

        start_time = time.time()
        result = self.solve_tsp(cities)
        elapsed = time.time() - start_time

        cities.clear()
        del cities

        return {
            'cities': n_cities,
            'distance': result['distance'],
            'elapsed': elapsed,
            'qubit': result['qubit'],
            'waited': result.get('waited', 0.0),
            'fallback': result.get('fallback', False),
        }

    def benchmark_grover(self, n_items: int = 100000, target: Any = None) -> Dict[str, Any]:
        import random
        random.seed(42)

        data = list(range(n_items))
        if target is None:
            target = n_items - 1

        start_time = time.time()
        result = self.grover_search_parallel(data, target)
        elapsed = time.time() - start_time

        data.clear()
        del data
        gc.collect()

        return {
            'items': n_items,
            'found': result['found'],
            'elapsed': elapsed,
            'partitions': result.get('partitions', 1)
        }

    # ═══════════════════════════════════════════════════════════
    # HEALTH
    # ═══════════════════════════════════════════════════════════

    def check_health(self) -> int:
        dead_count = 0
        recovered = []

        for qubit in self.qubits:
            if not qubit.active:
                dead_count += 1
                qubit.active = True
                qubit.coherence = 1.0
                recovered.append(qubit.id)

        if recovered:
            print(f"  ⚛️ Восстановлено кубитов: {len(recovered)}")
            if len(recovered) <= 5:
                for qid in recovered:
                    print(f"     {qid}")

        recovered.clear()
        del recovered

        return dead_count

    def measure_balance(self):
        tasks_per_agent = [q.tasks_completed for q in self.qubits]

        if not tasks_per_agent:
            return {'avg': 0, 'max': 0, 'min': 0, 'imbalance': 0, 'efficiency': 0}

        avg = sum(tasks_per_agent) / len(tasks_per_agent)
        max_load = max(tasks_per_agent)
        min_load = min(tasks_per_agent)
        imbalance = max_load - avg

        efficiency = avg / max_load if max_load > 0 else 0

        result = {
            'avg': avg,
            'max': max_load,
            'min': min_load,
            'imbalance': imbalance,
            'efficiency': efficiency,
            'total_agents': len(tasks_per_agent)
        }

        tasks_per_agent.clear()
        del tasks_per_agent

        return result

    # ═══════════════════════════════════════════════════════════
    # 🔗 v2.7: MemoryExchange — резервирование кубитов под задачу
    # ═══════════════════════════════════════════════════════════
    
    def available_qubits(self, kind: str = 'tsp') -> int:
        """
        🔗 v2.7: Сколько свободных кубитов сейчас?
        
        kind: 'tsp' | 'grover' | 'all'
        """
        if kind == 'tsp':
            pool = self.tsp_qubits
        elif kind == 'grover':
            pool = self.grover_qubits
        else:
            pool = self.qubits
        
        count = 0
        for q in pool:
            if q.is_available(kind):
                count += 1
        return count
    
    def reserve_qubits(self, n: int, kind: str = 'tsp', 
                       contract_id: str = None) -> List[Any]:
        """
        🔗 v2.7: Зарезервировать N кубитов под задачу.
        
        Возвращает список зарезервированных кубитов.
        Если свободных меньше N — резервирует сколько есть.
        
        contract_id — идентификатор контракта (для освобождения).
        """
        if kind == 'tsp':
            pool = self.tsp_qubits
        elif kind == 'grover':
            pool = self.grover_qubits
        else:
            pool = self.qubits
        
        reserved = []
        for q in pool:
            if len(reserved) >= n:
                break
            if q.is_available(kind):
                if q._acquire_busy(wait=False):
                    reserved.append(q)
        
        if contract_id and reserved:
            if not hasattr(self, '_reservations'):
                self._reservations = {}
            self._reservations[contract_id] = {
                'qubits': reserved,
                'kind': kind,
                'created': time.time(),
            }
        
        return reserved
    
    def release_reservation(self, contract_id: str) -> int:
        """
        🔗 v2.7: Освободить все кубиты резервации.
        
        Возвращает число освобождённых кубитов.
        """
        if not hasattr(self, '_reservations'):
            return 0
        
        reservation = self._reservations.pop(contract_id, None)
        if not reservation:
            return 0
        
        count = 0
        for q in reservation['qubits']:
            try:
                q._release_busy()
                count += 1
            except Exception:
                pass
        
        return count

    def serialize_reservation(self, contract_id: str) -> Dict[str, Any]:
        """
        🔗 v2.7: Сериализовать резервацию для передачи по сети.
        
        Возвращает dict — только метаданные.
        Кубиты НЕ передаются — они локальны.
        Данные задачи НЕ передаются — приватность.
        """
        if not hasattr(self, '_reservations'):
            return {}
        
        reservation = self._reservations.get(contract_id)
        if not reservation:
            return {}
        
        return {
            'contract_id': contract_id,
            'kind': reservation['kind'],
            'count': len(reservation['qubits']),
            'created': reservation['created'],
        }
    
    def stats_reservations(self) -> Dict[str, Any]:
        """
        🔗 v2.7: Сводка по всем резервациям.
        """
        if not hasattr(self, '_reservations'):
            return {'count': 0, 'total_qubits': 0, 'by_kind': {}}
        
        by_kind = {}
        total = 0
        for cid, res in self._reservations.items():
            kind = res['kind']
            n = len(res['qubits'])
            total += n
            by_kind[kind] = by_kind.get(kind, 0) + n
        
        return {
            'count': len(self._reservations),
            'total_qubits': total,
            'by_kind': by_kind,
        }    

    def serialize_reservation(self, contract_id: str) -> Dict[str, Any]:
        """
        🔗 v2.7: Сериализовать резервацию для передачи по сети.
        
        Возвращает dict — только метаданные.
        Кубиты НЕ передаются — они локальны.
        """
        if not hasattr(self, '_reservations'):
            return {}
        
        reservation = self._reservations.get(contract_id)
        if not reservation:
            return {}
        
        return {
            'contract_id': contract_id,
            'kind': reservation['kind'],
            'count': len(reservation['qubits']),
            'created': reservation['created'],
            # Анонимность: beacon_id узла, который владеет кубитами
            # (заполняется беконом, не кластером)
        }
    
    def stats_reservations(self) -> Dict[str, Any]:
        """
        🔗 v2.7: Сводка по всем резервациям.
        """
        if not hasattr(self, '_reservations'):
            return {'count': 0, 'total_qubits': 0, 'by_kind': {}}
        
        by_kind = {}
        total = 0
        for cid, res in self._reservations.items():
            kind = res['kind']
            n = len(res['qubits'])
            total += n
            by_kind[kind] = by_kind.get(kind, 0) + n
        
        return {
            'count': len(self._reservations),
            'total_qubits': total,
            'by_kind': by_kind,
        }

    # ═══════════════════════════════════════════════════════════
    # 🧘 v2.8: Гомеостаз кластера — сжатие/рост
    # ═══════════════════════════════════════════════════════════

    def shrink_to(self, qubits_per_core: int) -> int:
        """
        🧘 v2.8: Сжать кластер до qubits_per_core.
        
        Освобождает неактивные (не busy) кубиты с конца.
        Активные — не трогает.
        
        Возвращает: сколько кубитов освобождено.
        """
        if qubits_per_core >= self.QUBITS_PER_CORE:
            return 0
        
        target_total = self.cores * qubits_per_core
        current_total = len(self.qubits)
        
        if current_total <= target_total:
            return 0
        
        to_remove = current_total - target_total
        removed = 0
        
        with self.lock:
            # Вычисляем ОДИН РАЗ — до цикла
            tsp_count = len(self.tsp_qubits)
            grover_count = len(self.grover_qubits)
            total = len(self.qubits)

            if total == 0:
                return 0

            factor = target_total / total

            target_tsp = max(1, int(tsp_count * factor))
            target_grover = max(1, int(grover_count * factor))

            # Проходим ОДИН РАЗ
            new_qubits = []
            kept = {'tsp': 0, 'grover': 0, 'base': 0}

            for q in self.qubits:
                if hasattr(q, 'solve_tsp'):
                    q_type = 'tsp'
                elif hasattr(q, 'grover_search'):
                    q_type = 'grover'
                else:
                    q_type = 'base'
                
                target = {'tsp': target_tsp, 'grover': target_grover, 'base': 10**9}[q_type]
                
                if kept[q_type] < target and not q.busy:
                    new_qubits.append(q)
                    kept[q_type] += 1
                elif not q.busy and removed < to_remove:
                    removed += 1
                else:
                    new_qubits.append(q)
            
            self.qubits = new_qubits
            
            # Обновляем списки специализаций
            self.tsp_qubits = [q for q in self.qubits if hasattr(q, 'solve_tsp')]
            self.grover_qubits = [q for q in self.qubits if hasattr(q, 'grover_search')]
            
            # Обновляем параметры
            self.QUBITS_PER_CORE = qubits_per_core
            self.total_qubits = self.cores * qubits_per_core
        
        return removed
    
    def grow_to(self, qubits_per_core: int) -> int:
        """
        🌱 v2.8: Расширить кластер до qubits_per_core.
        
        Создаёт новые кубиты по аналогии с существующими.
        
        Возвращает: сколько кубитов добавлено.
        """
        if qubits_per_core <= self.QUBITS_PER_CORE:
            return 0
        
        # Создание новых кубитов — сложнее, отложим
        # Пока — только обновляем QUBITS_PER_CORE
        # Реальное создание — отдельная задача
        old_qpc = self.QUBITS_PER_CORE
        self.QUBITS_PER_CORE = qubits_per_core
        self.total_qubits = self.cores * qubits_per_core
        return (qubits_per_core - old_qpc) * self.cores

    def grow_by_creating(self, qubits_per_core: int) -> int:
        if qubits_per_core <= self.QUBITS_PER_CORE:
            return 0
        
        old_qpc = self.QUBITS_PER_CORE
        added = 0
        
        # 🌐 v2.9: все кубиты — универсальные
        for core_id in range(self.cores):
            for i in range(old_qpc, qubits_per_core):
                qubit_id = f"Q{core_id:02d}_{i:03d}"
                
                q = UniversalQubit(qubit_id, core_id, store_best_route=self.store_best_route)
                self.tsp_qubits.append(q)
                self.grover_qubits.append(q)
                
                self.qubits.append(q)
                added += 1
        
        with self.lock:
            self.QUBITS_PER_CORE = qubits_per_core
            self.total_qubits = self.cores * qubits_per_core
        
        return added               

    def measure_internal_coherence(self):
        coherences = [q.coherence for q in self.qubits]

        if not coherences:
            return {'min': 0, 'max': 0, 'avg': 0, 'delta': 0, 'n': 0}

        min_c = min(coherences)
        max_c = max(coherences)
        avg_c = sum(coherences) / len(coherences)
        delta = max_c - min_c

        result = {'min': min_c, 'max': max_c, 'avg': avg_c, 'delta': delta, 'n': len(coherences)}

        coherences.clear()
        del coherences

        return result

    def get_stats(self) -> Dict[str, Any]:
        return {
            'cores': self.cores,
            'qubits_per_core': self.QUBITS_PER_CORE,
            'total_qubits': self.total_qubits,
            'active_qubits': sum(1 for q in self.qubits if q.active),
            'tsp_qubits': len(self.tsp_qubits),
            'grover_qubits': len(self.grover_qubits),
            'tasks_total': self.tasks_total,
            'tasks_successful': self.tasks_successful,
            'uptime': time.time() - self.created_at,
            'optimal_batch_size': self.optimal_batch_size,
            'route_cache_hits': self.route_cache.hits,
            'route_cache_misses': self.route_cache.misses,
            'store_best_route': self.store_best_route,
            'busy_qubits': sum(1 for q in self.qubits if q.busy),
            'waiting_tasks': self.waiting_tasks,   # 🌀 v2.4
            'wait_events': self.wait_events,       # 🌀 v2.4
        }

    def get_qubit_stats(self, limit: int = 10) -> List[Dict[str, Any]]:
        return [q.get_stats() for q in self.qubits[:limit]]


# ═══════════════════════════════════════════════════════════════
# Запуск
# ═══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    print("⚛️ TEES-кластер v2.4 — тесты (игнорирование + очередь)")
    print("=" * 60)
    print(f"Numba: {NUMBA_AVAILABLE}, psutil: {PSUTIL_AVAILABLE}")
    print()

    qubits_per_core = int(os.environ.get('QUBITS_PER_CORE', 10000))
    print(f"Создаю кластер: qubits_per_core={qubits_per_core}")
    t0 = time.time()
    cluster = TeesCluster(qubits_per_core=qubits_per_core)
    t_create = time.time() - t0

    stats = cluster.get_stats()
    print(f"Создан за {t_create:.2f} сек")
    print(f"Ядер: {stats['cores']}")
    print(f"Кубитов: {stats['total_qubits']} ({stats['qubits_per_core']}/ядро)")
    print(f"TSP-кубитов: {stats['tsp_qubits']}")
    print(f"Гровер-кубитов: {stats['grover_qubits']}")
    print(f"Оптимальный размер батча: {stats['optimal_batch_size']}")
    print(f"store_best_route: {stats['store_best_route']}")
    print(f"busy_qubits: {stats['busy_qubits']}")
    print()

    if PSUTIL_AVAILABLE:
        proc = psutil.Process()
        rss_start = proc.memory_info().rss / 1e6
        print(f"📊 RSS до тестов: {rss_start:.1f} МБ")

    print("📊 SHA-256 бенчмарк...")
    bench = cluster.benchmark_sha256(1000)
    print(f"  Задач: {bench['tasks']}")
    print(f"  Время: {bench['elapsed']:.3f} сек")
    print(f"  Скорость: {bench['tasks_per_sec']:.0f} задач/сек")
    print()

    print("🗺️ TSP тест (50 городов)...")
    tsp_bench = cluster.benchmark_tsp(50)
    print(f"  Городов: {tsp_bench['cities']}")
    print(f"  Дистанция: {tsp_bench['distance']:.2f}")
    print(f"  Время: {tsp_bench['elapsed']:.3f} сек")
    print(f"  Кубит: {tsp_bench['qubit']}")
    print(f"  Ждал: {tsp_bench['waited']:.4f} сек")
    print(f"  Fallback: {tsp_bench['fallback']}")
    print()

    print("🗺️ TSP параллельный (100 городов, 10 групп)...")
    import random
    random.seed(42)
    cities_100 = [(random.random() * 100, random.random() * 100) for _ in range(100)]
    start = time.time()
    tsp_par = cluster.solve_tsp_parallel(cities_100, n_partitions=10)
    tsp_par_time = time.time() - start
    print(f"  Дистанция: {tsp_par['distance']:.2f}")
    print(f"  Время: {tsp_par_time:.3f} сек")
    print(f"  Кубитов: {tsp_par['qubits_used']}")
    print(f"  Ждали: {tsp_par['waited']:.4f} сек")
    print(f"  Fallback: {tsp_par['fallback']}")
    print()

    print("🔍 Гровер поиск (100,000 элементов)...")
    grover_bench = cluster.benchmark_grover(100000)
    print(f"  Элементов: {grover_bench['items']}")
    print(f"  Найден: {grover_bench['found']}")
    print(f"  Время: {grover_bench['elapsed']:.4f} сек")
    print(f"  Партиций: {grover_bench['partitions']}")
    print()

    print("⚡ TSP massive (5000 городов, 100% agents)...")
    random.seed(42)
    cities_5k = [(random.random() * 100, random.random() * 100) for _ in range(5000)]
    start = time.time()
    tsp_massive = cluster.solve_tsp_massive_parallel(cities_5k, agents_percent=100)
    tsp_massive_time = time.time() - start
    print(f"  Дистанция: {tsp_massive['distance']:.2f}")
    print(f"  Время: {tsp_massive_time:.3f} сек")
    print(f"  Агентов: {tsp_massive['agents_used']}")
    print(f"  Городов на агента: {tsp_massive.get('cities_per_agent', 0)}")
    print(f"  Батчей: {tsp_massive.get('n_batches', 0)}")
    print(f"  Размер батча: {tsp_massive.get('batch_size', 0)}")
    print(f"  Ждали: {tsp_massive['waited']:.4f} сек")
    print(f"  Fallback: {tsp_massive['fallback']}")
    print()

    print("📊 Статистика после тестов:")
    stats = cluster.get_stats()
    print(f"  busy_qubits: {stats['busy_qubits']}")
    print(f"  waiting_tasks: {stats['waiting_tasks']}")
    print(f"  wait_events: {stats['wait_events']}")
    print()

    print("🔍 Первые 5 кубитов:")
    for q in cluster.get_qubit_stats(5):
        specialties = q.get('specialties', {})
        spec_str = ", ".join(f"{k}:{v}" for k, v in specialties.items()) or "нет"
        busy_str = " [BUSY]" if q.get('busy') else ""
        print(f"  {q['id']}: core={q['core']}, tasks={q['tasks_completed']}{busy_str}, спец: {spec_str}")

    if PSUTIL_AVAILABLE:
        rss_end = proc.memory_info().rss / 1e6
        delta = rss_end - rss_start
        print()
        print(f"📊 RSS после тестов: {rss_end:.1f} МБ (Δ {delta:+.1f} МБ)")

    cities_100.clear()
    del cities_100
    cities_5k.clear()
    del cities_5k
    gc.collect()

    print()
    print("✅ Тесты завершены!")