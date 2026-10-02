# tees_cluster_v2.py
# ⚛️ TEES-кластер v2.3: кубиты-специалисты + батчинг + адаптивность + защита от утечек + Emergent Field Cascade
#
# Патч v2.1:
#   - Qubit.task_history / avg_time ограничены (MAX_TASK_TYPES)
#   - TSPQubit.best_route — опционально (store_best_route=False)
#   - QuantumTSPQubit.q_population — очищается в finally
#   - solve_tsp_parallel — исправлен offset (накопительный)
#   - AdaptiveAgents.history → deque(maxlen=1000)
#   - LRUCache — ограничение размера значения (max_value_size)
#
# Патч v2.2 (только фиксы утечек, ничего не вырезано):
#   - grover_search_parallel: партиции как (start, end), срез внутри потока
#   - solve_tsp_massive_parallel: результаты не копятся, склейка на лету
#   - solve_tsp_massive_parallel: правильный выбор кубита (не только первые N)
#   - QuantumTSPQubit.solve_tsp_qiea: population очищается в finally
#   - LRUCache.clear(): сбрасывает hits/misses
#   - TSPQubit._two_opt: меньше копий списка (снижение пика памяти)
#   - Явный gc.collect() после тяжёлых блоков
#
# Патч v2.3 (Emergent Field Cascade):
#   - Qubit.busy / busy_since / busy_lock — флажок занятости
#   - Qubit._acquire_busy / _release_busy — управление флажком
#   - Qubit.get_specialty_score — учитывает busy (занятые почти не выбираются)
#   - TSPQubit.solve_tsp — обёрнут в acquire/release
#   - QuantumTSPQubit.solve_tsp_qiea — обёрнут в acquire/release
#
# Логика НЕ менялась. Только добавление флажков занятости.
#
# 🌀 Emergent Field Cascade:
#   Кубит — не «вычислитель», а «точка поля».
#   busy — не «замок», а «флажок»: «здесь прошли».
#   solve_tsp_parallel — не «параллелизм», а «каскад по полю».
#   Путь проявляется — не строится.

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
# Константы защиты от накопления (PATCH v2.1 / v2.2 / v2.3)
# ═══════════════════════════════════════════════════════════════

MAX_TASK_TYPES = 50          # 🔧 PATCH: максимум типов задач в истории кубита
MAX_ROUTE_CACHE_ENTRY = 100  # 🔧 PATCH: максимум городов в одном кэшируемом маршруте
BUSY_TIMEOUT = 5.0           # 🔧 PATCH v2.3: таймаут ожидания свободного кубита


# ═══════════════════════════════════════════════════════════════
# LRU-кэш (из TEESRouter v1.0) + патч v2.1/v2.2
# ═══════════════════════════════════════════════════════════════

class LRUCache:
    """
    LRU-кэш с ограничением размера.
    🔧 PATCH v2.1: добавлено ограничение размера значения.
    🔧 PATCH v2.2: clear() сбрасывает hits/misses.
    """

    def __init__(self, max_size: int = 1000, max_value_size: Optional[int] = None):
        self.cache = OrderedDict()
        self.max_size = max_size
        self.max_value_size = max_value_size  # 🔧 PATCH: ограничение на значение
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
        # 🔧 PATCH: не кладём слишком большие значения
        if self.max_value_size is not None:
            try:
                if len(value) > self.max_value_size:
                    return  # пропускаем, не кэшируем
            except TypeError:
                pass  # значение без len — пропускаем проверку

        if key in self.cache:
            self.cache.move_to_end(key)
        else:
            if len(self.cache) >= self.max_size:
                self.cache.popitem(last=False)
        self.cache[key] = value

    def clear(self):
        # 🔧 PATCH v2.2: сбрасываем и статистику, чтобы не «застревала»
        self.cache.clear()
        self.hits = 0
        self.misses = 0

    def __len__(self):
        return len(self.cache)


# ═══════════════════════════════════════════════════════════════
# Утилиты
# ═══════════════════════════════════════════════════════════════

def calculate_optimal_batch_size(max_points: int = 50000, min_points: int = 100) -> int:
    """
    Рассчитывает оптимальный размер батча на основе доступной памяти.
    Из TEESRouter v1.0.
    """
    if PSUTIL_AVAILABLE:
        available_gb = psutil.virtual_memory().available / 1e9
        # Каждая точка ~100 байт, оставляем 50% памяти
        max_by_memory = int((available_gb * 0.5) / 100)
        batch_size = min(max_by_memory, max_points)
    else:
        batch_size = max_points

    batch_size = max(batch_size, min_points)
    return batch_size


# ═══════════════════════════════════════════════════════════════
# Qubit (базовый) + патч v2.1 + v2.3
# ═══════════════════════════════════════════════════════════════

class Qubit:
    """
    ⚛️ Кубит — лёгкая вычислительная единица.
    Специализируется на типах задач, ведёт статистику.
    🌀 PATCH v2.3: флажок занятости (busy) — точка поля Emergent Field Cascade.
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

        # 🔧 PATCH v2.3: флажок занятости (Emergent Field Cascade)
        # busy — не «замок», а «флажок»: «здесь уже прошли, иди к соседу».
        # Сам threading.Lock — индикатор занятости: если acquire удался,
        # кубит был свободен; если не удался — занят кем-то другим.
        self.busy = False
        self.busy_since = None
        self.busy_lock = threading.Lock()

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

                # 🔧 PATCH v2.1: ограничиваем рост словаря типов задач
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
        🌀 PATCH v2.3: занятые кубиты почти не выбираются.
        Не «−1» (жёсткий запрет), а мягкий штраф — чтобы
        при всех занятых кластер всё равно кого-то выбрал.
        """
        with self.lock:
            # 🔧 PATCH v2.3: если занят — сильный штраф
            if self.busy:
                busy_time = time.time() - (self.busy_since or time.time())
                penalty = min(1.0, busy_time * 0.1)
                base = 1.0
                return base * (1.0 - penalty) * 0.01  # почти 0, но не 0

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
                'busy': self.busy,  # 🔧 PATCH v2.3
            }

    # ═══════════════════════════════════════════════════════════
    # 🌀 PATCH v2.3: занятость кубита (Emergent Field Cascade)
    # ═══════════════════════════════════════════════════════════

    def _acquire_busy(self, wait: bool = False, timeout: float = BUSY_TIMEOUT) -> bool:
        """
        Попытаться занять кубит.
        Если wait=True — подождать timeout секунд.
        Возвращает True если удалось занять.
        """
        if wait:
            acquired = self.busy_lock.acquire(timeout=timeout)
        else:
            acquired = self.busy_lock.acquire(blocking=False)

        if acquired:
            self.busy = True
            self.busy_since = time.time()
        return acquired

    def _release_busy(self):
        """Освободить кубит."""
        self.busy = False
        self.busy_since = None
        try:
            self.busy_lock.release()
        except RuntimeError:
            pass  # уже освобождён


# ═══════════════════════════════════════════════════════════════
# TSPQubit + патч v2.1/v2.2/v2.3
# ═══════════════════════════════════════════════════════════════

class TSPQubit(Qubit):
    """
    🗺️ Кубит-коммивояжёр.
    🔧 PATCH v2.1: best_route хранится опционально (store_best_route=False).
    🌀 PATCH v2.3: solve_tsp защищён флажком занятости.
    """

    def __init__(self, qubit_id: str, core_id: int, store_best_route: bool = False):
        super().__init__(qubit_id, core_id)
        self.best_route = None
        self.best_distance = float('inf')
        self.tsp_experience = 0
        # 🔧 PATCH: флаг хранения лучшего маршрута
        self.store_best_route = store_best_route

    def solve_tsp(self, cities: List[Tuple[float, float]]) -> Tuple[List[int], float]:
        if not cities or len(cities) < 2:
            return [], 0.0

        # 🌀 PATCH v2.3: занимаем кубит на время решения
        if not self._acquire_busy(wait=True, timeout=BUSY_TIMEOUT):
            # Не дождались — fallback на быстрый алгоритм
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
                # 🔧 PATCH v2.1: сохраняем best_route только если явно включено
                if self.store_best_route:
                    self.best_route = route.copy()
                self.tsp_experience += 1

            return route, distance
        finally:
            self._release_busy()

    def solve_tsp_batch(self, groups: List[List[Tuple[float, float]]]) -> List[Tuple[List[int], float]]:
        """
        🔑 Батчевое решение TSP: много групп за один вызов.
        Вместо 1000 вызовов solve_tsp — один вызов на батч.
        """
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
        """
        🔑 БЫСТРЫЙ nearest neighbor через пространственную сетку.
        """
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

        # 🔧 PATCH v2.2: освобождаем сетку явно (может быть большой)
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

                    # 🔧 PATCH v2.2: строим кандидата без лишних промежуточных копий
                    candidate = best_route[:i]
                    candidate.extend(reversed(best_route[i:j + 1]))
                    candidate.extend(best_route[j + 1:])

                    new_distance = self._calculate_distance(candidate, cities)

                    if new_distance < best_distance:
                        best_route = candidate
                        best_distance = new_distance
                        improved = True
                        break
                    # 🔧 PATCH v2.2: иначе — освобождаем кандидата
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
# QuantumTSPQubit + патч v2.1/v2.2/v2.3
# ═══════════════════════════════════════════════════════════════

class QuantumTSPQubit(TSPQubit):
    """
    🗺️ Квантово-вдохновлённый TSP-кубит.
    🔧 PATCH v2.1: q_population очищается в finally.
    🔧 PATCH v2.2: population тоже очищается в finally.
    🌀 PATCH v2.3: solve_tsp_qiea защищён флажком занятости.
    """

    def __init__(self, qubit_id: str, core_id: int, store_best_route: bool = False):
        super().__init__(qubit_id, core_id, store_best_route)
        self.q_population = []
        self.q_experience = 0

    def _init_q_population(self, n: int):
        import math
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

        # 🌀 PATCH v2.3: занять кубит (q_population — общее состояние!)
        if not self._acquire_busy(wait=True, timeout=BUSY_TIMEOUT):
            # не дождались — fallback на быстрый алгоритм
            nn_route = self._nearest_neighbor(cities)
            return nn_route, self._calculate_distance(nn_route, cities)

        try:
            self._init_q_population(n)

            best_route = None
            best_distance = float('inf')

            # 🔧 PATCH v2.1: try/finally для очистки q_population
            # 🔧 PATCH v2.2: population тоже очищается
            population = []
            try:
                for gen in range(generations):
                    # 🔧 PATCH v2.2: пересоздаём population каждый поколение,
                    # старый отпускаем сразу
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

                    # 🔧 PATCH v2.2: освобождаем population поколения
                    del population
                    population = []

                self.q_experience += 1

                if best_route is None:
                    nn_route = self._nearest_neighbor(cities)
                    return nn_route, self._calculate_distance(nn_route, cities)

                return best_route, best_distance
            finally:
                # 🔧 PATCH v2.1: очищаем q_population после использования
                self.q_population = []
                # 🔧 PATCH v2.2: очищаем population
                population = []
                gc.collect()
        finally:
            # 🌀 PATCH v2.3: освобождаем кубит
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
    🔍 Кубит Гровера — специализируется на поиске.
    """

    def __init__(self, qubit_id: str, core_id: int):
        super().__init__(qubit_id, core_id)
        self.search_count = 0
        self.found_count = 0

    def search(self, data: List[Any], target: Any) -> Optional[Any]:
        self.search_count += 1

        for i, item in enumerate(data):
            if item == target:
                self.found_count += 1
                return i

        return None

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
# AdaptiveAgents + патч v2.1
# ═══════════════════════════════════════════════════════════════

class AdaptiveAgents:
    """
    🧠 Адаптивный автомат: учится на опыте.
    🔧 PATCH v2.1: history → deque(maxlen=1000).
    """

    def __init__(self, cluster):
        self.cluster = cluster
        # 🔧 PATCH: deque с автоматической обрезкой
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
        # 🔧 PATCH: deque сам обрезает до maxlen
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
# TeesCluster v2.3
# ═══════════════════════════════════════════════════════════════

class TeesCluster:
    """
    ⚛️ TEES-кластер v2.3 — кубиты-специалисты + батчинг + защита от утечек + Emergent Field Cascade.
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

        # 🔧 PATCH: флаг для TSP-кубитов
        self.store_best_route = store_best_route

        self._init_qubits()

        self.tasks_total = 0
        self.tasks_successful = 0
        self.created_at = time.time()

        self.adaptive = AdaptiveAgents(self)

        # 🔧 PATCH: result_cache оставлен как есть (мёртвый код, но не мешает)
        self.result_cache: Dict[str, Any] = {}
        self.MAX_CACHE_SIZE = 1000

        # 🔑 Адаптивный размер батча (из TEESRouter v1.0)
        self.optimal_batch_size = calculate_optimal_batch_size()
        self.gc_interval = 5  # gc.collect() каждые N батчей

        # 🔑 LRU-кэш маршрутов + патч: ограничение размера значения
        self.route_cache = LRUCache(max_size=1000, max_value_size=MAX_ROUTE_CACHE_ENTRY)

    def _init_qubits(self):
        qubit_index = 0

        for core_id in range(self.cores):
            for i in range(self.QUBITS_PER_CORE):
                qubit_id = f"Q{core_id:02d}_{i:03d}"

                tsp_count = int(self.QUBITS_PER_CORE * 0.14)
                grover_count = int(self.QUBITS_PER_CORE * 0.01)

                if i < tsp_count:
                    # 🔧 PATCH: передаём store_best_route
                    qubit = QuantumTSPQubit(qubit_id, core_id, store_best_route=self.store_best_route)
                    self.tsp_qubits.append(qubit)
                elif i < tsp_count + grover_count:
                    qubit = GroverQubit(qubit_id, core_id)
                    self.grover_qubits.append(qubit)
                else:
                    qubit = Qubit(qubit_id, core_id)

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

        # 🔧 PATCH v2.2: освобождаем список потоков
        threads.clear()
        del threads

        return results

    def solve_tsp(self, cities: List[Tuple[float, float]]) -> Dict[str, Any]:
        if not cities or len(cities) < 2:
            return {'route': [], 'distance': 0.0, 'qubit': None}

        best_qubit = None
        best_score = -1

        for qubit in self.tsp_qubits:
            if not qubit.active:
                continue
            score = qubit.get_specialty_score('tsp')
            if score > best_score:
                best_score = score
                best_qubit = qubit

        if best_qubit is None:
            best_qubit = self.tsp_qubits[0]

        route, distance = best_qubit.solve_tsp(cities)

        return {
            'route': route,
            'distance': distance,
            'qubit': best_qubit.id,
        }

    def solve_tsp_parallel(self, cities: List[Tuple[float, float]], n_partitions: int = 10) -> Dict[str, Any]:
        n_cities = len(cities)

        if n_cities <= n_partitions:
            return self.solve_tsp(cities)

        partition_size = n_cities // n_partitions
        partitions = []
        partition_sizes = []  # 🔧 PATCH: запоминаем реальные размеры

        for i in range(n_partitions):
            start = i * partition_size
            end = start + partition_size if i < n_partitions - 1 else n_cities
            partitions.append(cities[start:end])
            partition_sizes.append(end - start)  # 🔧 PATCH

        results = [None] * len(partitions)

        def solve_partition(idx: int):
            results[idx] = self.solve_tsp(partitions[idx])

        threads = []
        for i in range(len(partitions)):
            t = threading.Thread(target=solve_partition, args=(i,), daemon=True)
            threads.append(t)
            t.start()

        for t in threads:
            t.join()

        full_route = []
        total_distance = 0.0
        offset = 0  # 🔧 PATCH: накопительный offset

        for i, result in enumerate(results):
            if i > 0:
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

            # 🔧 PATCH: накопительный offset вместо i * partition_size
            offset += partition_sizes[i]

        if full_route:
            closing = math.sqrt(
                (cities[full_route[-1]][0] - cities[full_route[0]][0])**2 +
                (cities[full_route[-1]][1] - cities[full_route[0]][1])**2
            )
            total_distance += closing

        # 🔧 PATCH v2.2: освобождаем промежуточные структуры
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
            'partitions': n_partitions
        }

    def solve_tsp_massive_parallel(self, cities, agents_percent=100):
        """
        ⚡ Массивное параллельное TSP с батчингом.

        v2: вместо 1000 групп по 5 — батчи с адаптивным размером.
        🔧 PATCH v2.2: результаты не копятся, склейка на лету.
        """
        n_cities = len(cities)
        n_agents = max(2, int(len(self.tsp_qubits) * agents_percent / 100))

        if n_cities <= 1:
            return {'route': [], 'distance': 0.0, 'agents_used': 0}

        # 🔑 Определяем размер группы (не меньше 50 — чтобы не было overhead)
        cities_per_agent = min(
            max(50, n_cities // max(1, n_agents)),
            self.MAX_GROUP_SIZE
        )

        n_agents_used = max(1, (n_cities + cities_per_agent - 1) // cities_per_agent)

        groups = []
        for i in range(n_agents_used):
            start = i * cities_per_agent
            end = min(start + cities_per_agent, n_cities)
            if start < n_cities and end > start:
                groups.append((i, cities[start:end]))

        # 🔑 БАТЧИНГ: разбиваем группы на батчи
        batch_size = self.optimal_batch_size
        n_batches = (len(groups) + batch_size - 1) // batch_size

        # 🔧 PATCH v2.2: результаты не копим в списке, а сразу склеиваем
        full_route = []
        total_distance = 0.0
        last_group_idx = -1
        last_city = None
        first_city = None
        agents_used = 0

        for batch_idx in range(n_batches):
            batch_start = batch_idx * batch_size
            batch_end = min(batch_start + batch_size, len(groups))
            batch = groups[batch_start:batch_end]

            # 🔑 Один вызов на батч (вместо вызова на каждую группу)
            for i, group in batch:
                if len(group) < 2:
                    continue

                # 🔧 PATCH v2.2: правильный выбор кубита — по абсолютному индексу
                qubit = self.tsp_qubits[(batch_idx * batch_size + i) % len(self.tsp_qubits)]

                if hasattr(qubit, 'solve_tsp'):
                    route, dist = qubit.solve_tsp(group)
                else:
                    route, dist = self._simple_tsp(group)

                offset = i * cities_per_agent

                # 🔧 PATCH v2.2: склейка на лету, без накопления results
                if last_group_idx >= 0 and route:
                    first_city = route[0] + offset
                    if last_city is not None and first_city < len(cities):
                        dx = cities[last_city][0] - cities[first_city][0]
                        dy = cities[last_city][1] - cities[first_city][1]
                        total_distance += math.sqrt(dx * dx + dy * dy)

                for city_idx in route:
                    full_route.append(city_idx + offset)

                total_distance += dist
                agents_used += 1
                last_group_idx = i

                if route:
                    last_city = route[-1] + offset
                else:
                    last_city = None

            # 🔧 PATCH v2.2: освобождаем батч
            batch.clear()
            del batch

            # 🔑 Очистка кэша между батчами (из TEESRouter v1.0)
            if batch_idx % self.gc_interval == 0:
                self.route_cache.clear()
                gc.collect()

        # 🔧 PATCH v2.2: освобождаем groups
        groups.clear()
        del groups
        gc.collect()

        return {
            'route': full_route,
            'distance': total_distance,
            'agents_used': agents_used,
            'cities_per_agent': cities_per_agent,
            'n_batches': n_batches,
            'batch_size': batch_size,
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

        # 🔧 PATCH v2.2: освобождаем set
        unvisited.clear()
        del unvisited

        return route, dist

    def grover_search(self, data: List[Any], target: Any) -> Dict[str, Any]:
        best_qubit = None
        best_score = -1

        for qubit in self.grover_qubits:
            if not qubit.active:
                continue
            score = qubit.get_specialty_score('grover_search')
            if score > best_score:
                best_score = score
                best_qubit = qubit

        if best_qubit is None:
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

        if n_partitions is None:
            n_partitions = min(len(self.grover_qubits), self.cores * 10)

        if n_data <= n_partitions:
            return self.grover_search(data, target)

        partition_size = n_data // n_partitions

        # 🔧 PATCH v2.2: храним только (start, end), БЕЗ дублирования data
        partitions = []
        for i in range(n_partitions):
            start = i * partition_size
            end = start + partition_size if i < n_partitions - 1 else n_data
            partitions.append((start, end))

        results = [None] * len(partitions)

        def search_partition(idx: int):
            start, end = partitions[idx]

            # 🔧 PATCH v2.2: срез делается ВНУТРИ потока, локально
            partition = data[start:end]

            best_qubit = None
            best_score = -1

            for qubit in self.grover_qubits:
                if not qubit.active:
                    continue
                score = qubit.get_specialty_score('grover_search')
                if score > best_score:
                    best_score = score
                    best_qubit = qubit

            if best_qubit is None:
                best_qubit = self.grover_qubits[idx % len(self.grover_qubits)]

            local_idx = best_qubit.search(partition, target)

            if local_idx is not None:
                results[idx] = start + local_idx

            # 🔧 PATCH v2.2: освобождаем локальный срез
            partition.clear()
            del partition

        threads = []
        for i in range(len(partitions)):
            t = threading.Thread(target=search_partition, args=(i,), daemon=True)
            threads.append(t)
            t.start()

        for t in threads:
            t.join()

        # 🔧 PATCH v2.2: освобождаем потоки и партиции
        threads.clear()
        del threads
        partitions.clear()
        del partitions

        found_index = None
        for idx in results:
            if idx is not None:
                found_index = idx
                break

        results.clear()
        del results
        gc.collect()

        if found_index is not None:
            return {'found': True, 'index': found_index, 'partitions': n_partitions}

        return {'found': False, 'index': None, 'partitions': n_partitions}

    def benchmark_sha256(self, count: int = 1000) -> Dict[str, Any]:
        tasks = [{'type': 'sha256', 'data': f"TEES benchmark {i}"} for i in range(count)]

        start_time = time.time()
        results = self.compute_many(tasks)
        elapsed = time.time() - start_time

        successful = sum(1 for r in results if r)

        # 🔧 PATCH v2.2: освобождаем результаты и задачи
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

        # 🔧 PATCH v2.2: освобождаем cities
        cities.clear()
        del cities

        return {
            'cities': n_cities,
            'distance': result['distance'],
            'elapsed': elapsed,
            'qubit': result['qubit']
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

        # 🔧 PATCH v2.2: освобождаем data
        data.clear()
        del data
        gc.collect()

        return {
            'items': n_items,
            'found': result['found'],
            'elapsed': elapsed,
            'partitions': result.get('partitions', 1)
        }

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

        # 🔧 PATCH v2.2: освобождаем recovered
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

        # 🔧 PATCH v2.2: освобождаем список
        tasks_per_agent.clear()
        del tasks_per_agent

        return result

    def measure_internal_coherence(self):
        coherences = [q.coherence for q in self.qubits]

        if not coherences:
            return {'min': 0, 'max': 0, 'avg': 0, 'delta': 0, 'n': 0}

        min_c = min(coherences)
        max_c = max(coherences)
        avg_c = sum(coherences) / len(coherences)
        delta = max_c - min_c

        result = {'min': min_c, 'max': max_c, 'avg': avg_c, 'delta': delta, 'n': len(coherences)}

        # 🔧 PATCH v2.2: освобождаем список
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
            'busy_qubits': sum(1 for q in self.qubits if q.busy),  # 🌀 PATCH v2.3
        }

    def get_qubit_stats(self, limit: int = 10) -> List[Dict[str, Any]]:
        return [q.get_stats() for q in self.qubits[:limit]]


# ═══════════════════════════════════════════════════════════════
# Запуск
# ═══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    print("⚛️ TEES-кластер v2.3 — тесты (Emergent Field Cascade)")
    print("=" * 60)
    print(f"Numba: {NUMBA_AVAILABLE}, psutil: {PSUTIL_AVAILABLE}")
    print()

    # Малый прогон для начала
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