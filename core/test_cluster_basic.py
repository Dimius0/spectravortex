# core/test_cluster_basic.py
# 🧪 Базовые тесты tees_cluster_v2.2 — БЕЗ pytest
#
# Запуск:
#   cd core
#   python test_cluster_basic.py
#
# Что проверяем:
#   - создание кластера
#   - SHA-256 / MD5
#   - TSP (базовый, параллельный, massive)
#   - Grover (обычный, параллельный)
#   - граничные случаи
#   - LRUCache, AdaptiveAgents
#   - кубиты напрямую
#   - производительность (тайминги)

import os
import sys
import time
import random
import hashlib
import traceback

# core/ — первым в пути (чтобы import работал без установки)
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from tees_cluster_v2 import (
    TeesCluster,
    Qubit,
    TSPQubit,
    QuantumTSPQubit,
    GroverQubit,
    LRUCache,
    AdaptiveAgents,
    calculate_optimal_batch_size,
)


# ═══════════════════════════════════════════════════════════════
# МИНИ-РАННЕР
# ═══════════════════════════════════════════════════════════════

class TestRunner:
    """Простой раннер: собирает test_* функции и методы, запускает, считает."""
    
    def __init__(self):
        self.passed = 0
        self.failed = 0
        self.errors = []
        self.skipped = 0
        self.current_class = None
        self.start_time = 0
    
    def run_all(self, module):
        """Запустить все тесты в модуле."""
        self.start_time = time.time()
        
        print("=" * 70)
        print("  🧪 TEES-кластер: базовые тесты")
        print("=" * 70)
        print()
        
        # 1. Функции верхнего уровня
        for name in sorted(dir(module)):
            if name.startswith('test_'):
                obj = getattr(module, name)
                if callable(obj) and not isinstance(obj, type):
                    self._run_function(name, obj)
        
        # 2. Классы Test*
        for cls_name in sorted(dir(module)):
            if cls_name.startswith('Test') and not cls_name == 'TestRunner':
                cls = getattr(module, cls_name)
                if isinstance(cls, type):
                    self._run_class(cls_name, cls)
        
        self._print_summary()
        return self.failed == 0
    
    def _run_class(self, cls_name, cls):
        """Запустить все методы класса."""
        print(f"\n  📦 {cls_name}")
        print(f"  {'-' * 60}")
        
        # Фикстуры уровня класса (если есть)
        instance = None
        try:
            # Пробуем создать с фикстурами
            fixture_methods = [
                m for m in dir(cls)
                if m.startswith('setup_') or m == 'setup_class'
            ]
            for fm in fixture_methods:
                getattr(cls, fm)()
            
            instance = cls()
        except Exception as e:
            print(f"    ❌ Не удалось создать {cls_name}: {e}")
            self.failed += 1
            self.errors.append((cls_name, str(e)))
            return
        
        # Запускаем test_* методы
        for method_name in sorted(dir(instance)):
            if method_name.startswith('test_'):
                method = getattr(instance, method_name)
                if callable(method):
                    self._run_method(cls_name, method_name, method)
        
        # Фикстуры teardown
        try:
            for fm in ['teardown_class']:
                if hasattr(cls, fm):
                    getattr(cls, fm)()
        except Exception:
            pass
    
    def _run_method(self, cls_name, method_name, method):
        """Запустить один метод."""
        full_name = f"{cls_name}.{method_name}"
        try:
            method()
            self.passed += 1
            print(f"    ✅ {method_name}")
        except AssertionError as e:
            self.failed += 1
            self.errors.append((full_name, f"AssertionError: {e}"))
            print(f"    ❌ {method_name}: {e}")
        except Exception as e:
            self.failed += 1
            self.errors.append((full_name, f"{type(e).__name__}: {e}"))
            print(f"    ❌ {method_name}: {type(e).__name__}: {e}")
            if os.environ.get('TEES_DEBUG'):
                traceback.print_exc()
    
    def _run_function(self, name, func):
        """Запустить функцию верхнего уровня."""
        try:
            func()
            self.passed += 1
            print(f"  ✅ {name}")
        except AssertionError as e:
            self.failed += 1
            self.errors.append((name, f"AssertionError: {e}"))
            print(f"  ❌ {name}: {e}")
        except Exception as e:
            self.failed += 1
            self.errors.append((name, f"{type(e).__name__}: {e}"))
            print(f"  ❌ {name}: {type(e).__name__}: {e}")
            if os.environ.get('TEES_DEBUG'):
                traceback.print_exc()
    
    def _print_summary(self):
        elapsed = time.time() - self.start_time
        print()
        print("=" * 70)
        print(f"  📊 ИТОГИ")
        print("=" * 70)
        print(f"  ✅ PASSED:  {self.passed}")
        print(f"  ❌ FAILED:  {self.failed}")
        print(f"  ⏱️  ВРЕМЯ:  {elapsed:.2f} сек")
        print("=" * 70)
        
        if self.errors:
            print()
            print("  🔍 ДЕТАЛИ ОШИБОК:")
            for name, err in self.errors[:20]:
                print(f"    ❌ {name}")
                print(f"       {err}")
            if len(self.errors) > 20:
                print(f"    ... и ещё {len(self.errors) - 20}")


# ═══════════════════════════════════════════════════════════════
# ГЛОБАЛЬНЫЕ ФИКСТУРЫ (создаются один раз)
# ═══════════════════════════════════════════════════════════════

_SMALL_CLUSTER = None
_TINY_CLUSTER = None
_SAMPLE_CITIES = None
_LARGE_CITIES = None


def setup_fixtures():
    """Создаём кластеры один раз для всех тестов."""
    global _SMALL_CLUSTER, _TINY_CLUSTER, _SAMPLE_CITIES, _LARGE_CITIES
    
    if _SMALL_CLUSTER is not None:
        return
    
    print("  🔧 Создаю фикстуры...")
    t0 = time.time()
    _SMALL_CLUSTER = TeesCluster(qubits_per_core=100)
    _TINY_CLUSTER = TeesCluster(qubits_per_core=10)
    
    random.seed(42)
    _SAMPLE_CITIES = [(random.random() * 100, random.random() * 100) for _ in range(10)]
    _LARGE_CITIES = [(random.random() * 100, random.random() * 100) for _ in range(100)]
    
    stats = _SMALL_CLUSTER.get_stats()
    print(f"  🔧 Готово: {stats['total_qubits']} кубитов, {time.time() - t0:.2f} сек")
    print()


# ═══════════════════════════════════════════════════════════════
# 1. СОЗДАНИЕ КЛАСТЕРА
# ═══════════════════════════════════════════════════════════════

class TestCreation:
    def test_cluster_created(self):
        stats = _SMALL_CLUSTER.get_stats()
        assert stats['total_qubits'] > 0
        assert stats['qubits_per_core'] == 100
        assert stats['cores'] >= 1
    
    def test_qubit_types_distribution(self):
        stats = _SMALL_CLUSTER.get_stats()
        assert stats['tsp_qubits'] > 0
        assert stats['grover_qubits'] > 0
        assert stats['tsp_qubits'] < stats['total_qubits']
        assert stats['grover_qubits'] < stats['total_qubits']
    
    def test_all_qubits_active(self):
        stats = _SMALL_CLUSTER.get_stats()
        assert stats['active_qubits'] == stats['total_qubits']
    
    def test_batch_size_computed(self):
        assert _SMALL_CLUSTER.optimal_batch_size >= 100


# ═══════════════════════════════════════════════════════════════
# 2. SHA-256 / MD5
# ═══════════════════════════════════════════════════════════════

class TestSha256:
    def test_single_sha256(self):
        result = _SMALL_CLUSTER.compute({'type': 'sha256', 'data': 'test'})
        assert result is not None
        assert len(result) == 1
        assert result[0] is not None
        assert len(result[0]) == 64
    
    def test_sha256_correctness(self):
        expected = hashlib.sha256(b'hello').hexdigest()
        result = _SMALL_CLUSTER.compute({'type': 'sha256', 'data': 'hello'})
        assert result[0] == expected
    
    def test_sha256_many(self):
        tasks = [{'type': 'sha256', 'data': f'item{i}'} for i in range(100)]
        results = _SMALL_CLUSTER.compute_many(tasks)
        assert len(results) == 100
        assert all(r is not None for r in results)
        assert all(len(r) == 64 for r in results)
    
    def test_md5(self):
        result = _SMALL_CLUSTER.compute({'type': 'md5', 'data': 'test'})
        assert result[0] is not None
        assert len(result[0]) == 32


# ═══════════════════════════════════════════════════════════════
# 3. TSP — БАЗОВЫЙ
# ═══════════════════════════════════════════════════════════════

class TestTspBasic:
    def test_tsp_small(self):
        result = _SMALL_CLUSTER.solve_tsp(_SAMPLE_CITIES)
        assert 'route' in result
        assert 'distance' in result
        assert 'qubit' in result
        assert len(result['route']) == len(_SAMPLE_CITIES)
        assert result['distance'] > 0
    
    def test_tsp_route_is_permutation(self):
        result = _SMALL_CLUSTER.solve_tsp(_SAMPLE_CITIES)
        assert sorted(result['route']) == list(range(len(_SAMPLE_CITIES)))
    
    def test_tsp_two_cities(self):
        result = _SMALL_CLUSTER.solve_tsp([(0, 0), (1, 1)])
        assert result['distance'] > 0
        assert len(result['route']) == 2
    
    def test_tsp_one_city(self):
        result = _SMALL_CLUSTER.solve_tsp([(0, 0)])
        assert result['route'] == [] or len(result['route']) == 1
    
    def test_tsp_empty(self):
        result = _SMALL_CLUSTER.solve_tsp([])
        assert result['route'] == []
        assert result['distance'] == 0.0
    
    def test_tsp_distance_reasonable(self):
        result = _SMALL_CLUSTER.solve_tsp(_SAMPLE_CITIES)
        assert result['distance'] > 0
        assert result['distance'] < len(_SAMPLE_CITIES) * 200


# ═══════════════════════════════════════════════════════════════
# 4. TSP — ПАРАЛЛЕЛЬНЫЙ
# ═══════════════════════════════════════════════════════════════

class TestTspParallel:
    def test_tsp_parallel_runs(self):
        result = _SMALL_CLUSTER.solve_tsp_parallel(_LARGE_CITIES, n_partitions=10)
        assert 'route' in result
        assert 'distance' in result
        assert len(result['route']) == len(_LARGE_CITIES)
    
    def test_tsp_parallel_route_is_permutation(self):
        result = _SMALL_CLUSTER.solve_tsp_parallel(_LARGE_CITIES, n_partitions=10)
        assert sorted(result['route']) == list(range(len(_LARGE_CITIES)))
    
    def test_tsp_massive_runs(self):
        random.seed(42)
        cities = [(random.random() * 100, random.random() * 100) for _ in range(500)]
        result = _SMALL_CLUSTER.solve_tsp_massive_parallel(cities, agents_percent=50)
        assert 'route' in result
        assert 'distance' in result
        assert 'agents_used' in result
        assert result['agents_used'] > 0
    
    def test_tsp_massive_returns_batch_info(self):
        random.seed(42)
        cities = [(random.random() * 100, random.random() * 100) for _ in range(500)]
        result = _SMALL_CLUSTER.solve_tsp_massive_parallel(cities, agents_percent=50)
        assert 'n_batches' in result
        assert 'batch_size' in result
        assert 'cities_per_agent' in result
        assert result['n_batches'] >= 1


# ═══════════════════════════════════════════════════════════════
# 5. GROVER
# ═══════════════════════════════════════════════════════════════

class TestGrover:
    def test_grover_found(self):
        data = list(range(100))
        result = _SMALL_CLUSTER.grover_search(data, 42)
        assert result['found'] is True
        assert result['index'] == 42
    
    def test_grover_not_found(self):
        data = list(range(100))
        result = _SMALL_CLUSTER.grover_search(data, 999)
        assert result['found'] is False
        assert result['index'] is None
    
    def test_grover_parallel_found(self):
        data = list(range(10000))
        result = _SMALL_CLUSTER.grover_search_parallel(data, 7777)
        assert result['found'] is True
        assert result['index'] == 7777
    
    def test_grover_parallel_not_found(self):
        data = list(range(10000))
        result = _SMALL_CLUSTER.grover_search_parallel(data, 999999)
        assert result['found'] is False
    
    def test_grover_empty(self):
        result = _SMALL_CLUSTER.grover_search([], 42)
        assert result['found'] is False


# ═══════════════════════════════════════════════════════════════
# 6. ГРАНИЧНЫЕ СЛУЧАИ
# ═══════════════════════════════════════════════════════════════

class TestEdgeCases:
    def test_tiny_cluster_works(self):
        result = _TINY_CLUSTER.compute({'type': 'sha256', 'data': 'tiny'})
        assert result[0] is not None
    
    def test_unknown_task_type(self):
        result = _SMALL_CLUSTER.compute({'type': 'unknown', 'data': 'x'})
        assert result is not None
    
    def test_negative_coordinates(self):
        cities = [(-10, -10), (10, 10), (-5, 5), (5, -5)]
        result = _SMALL_CLUSTER.solve_tsp(cities)
        assert result['distance'] > 0
        assert len(result['route']) == 4
    
    def test_all_cities_same_point(self):
        cities = [(5, 5)] * 10
        result = _SMALL_CLUSTER.solve_tsp(cities)
        assert result['distance'] == 0.0


# ═══════════════════════════════════════════════════════════════
# 7. LRU-КЭШ
# ═══════════════════════════════════════════════════════════════

class TestLRUCache:
    def test_cache_put_get(self):
        cache = LRUCache(max_size=3)
        cache.put('a', 1)
        cache.put('b', 2)
        assert cache.get('a') == 1
        assert cache.get('b') == 2
    
    def test_cache_eviction(self):
        cache = LRUCache(max_size=3)
        cache.put('a', 1)
        cache.put('b', 2)
        cache.put('c', 3)
        cache.put('d', 4)
        assert cache.get('a') is None
        assert cache.get('d') == 4
    
    def test_cache_value_size_limit(self):
        cache = LRUCache(max_size=10, max_value_size=5)
        cache.put('small', [1, 2, 3])
        cache.put('big', [1, 2, 3, 4, 5, 6, 7])
        assert cache.get('small') == [1, 2, 3]
        assert cache.get('big') is None
    
    def test_cache_clear_resets_stats(self):
        cache = LRUCache(max_size=3)
        cache.put('a', 1)
        cache.get('a')
        cache.get('missing')
        assert cache.hits == 1
        assert cache.misses == 1
        cache.clear()
        assert cache.hits == 0
        assert cache.misses == 0


# ═══════════════════════════════════════════════════════════════
# 8. ADAPTIVE AGENTS
# ═══════════════════════════════════════════════════════════════

class TestAdaptive:
    def test_adaptive_record_and_stats(self):
        adaptive = _SMALL_CLUSTER.adaptive
        adaptive.record(100, 50, 1.5)
        adaptive.record(100, 60, 1.2)
        adaptive.record(200, 40, 3.0)
        stats = adaptive.get_stats()
        assert stats['experiments'] >= 3
    
    def test_adaptive_deque_limit(self):
        adaptive = _SMALL_CLUSTER.adaptive
        for i in range(2000):
            adaptive.record(100, 50, float(i))
        assert len(adaptive.history) <= 1000
    
    def test_adaptive_get_optimal_percent(self):
        adaptive = _SMALL_CLUSTER.adaptive
        adaptive.record(1000, 50, 5.0)
        percent = adaptive.get_optimal_percent(1000)
        assert 5 <= percent <= 100


# ═══════════════════════════════════════════════════════════════
# 9. КУБИТЫ НАПРЯМУЮ
# ═══════════════════════════════════════════════════════════════

class TestQubitDirect:
    def test_qubit_sha256(self):
        q = Qubit('test_q', 0)
        result = q.compute({'type': 'sha256', 'data': 'x'})
        assert result is not None
        assert q.tasks_completed == 1
    
    def test_tsp_qubit_solves(self):
        q = TSPQubit('tsp_q', 0)
        route, dist = q.solve_tsp(_SAMPLE_CITIES)
        assert len(route) == len(_SAMPLE_CITIES)
        assert dist > 0
    
    def test_quantum_tsp_qubit(self):
        q = QuantumTSPQubit('quantum_q', 0)
        route, dist = q.solve_tsp(_SAMPLE_CITIES)
        assert len(route) == len(_SAMPLE_CITIES)
        assert dist > 0
    
    def test_grover_qubit(self):
        q = GroverQubit('grover_q', 0)
        data = list(range(100))
        idx = q.search(data, 42)
        assert idx == 42
        assert q.search_count == 1
        assert q.found_count == 1
    
    def test_qubit_specialty_score_grows(self):
        q = Qubit('spec_q', 0)
        before = q.get_specialty_score('sha256')
        q.compute({'type': 'sha256', 'data': 'a'})
        q.compute({'type': 'sha256', 'data': 'b'})
        after = q.get_specialty_score('sha256')
        assert after > before
    
    def test_qubit_stats(self):
        q = Qubit('stats_q', 0)
        q.compute({'type': 'sha256', 'data': 'x'})
        stats = q.get_stats()
        assert stats['id'] == 'stats_q'
        assert stats['tasks_completed'] == 1
        assert 'sha256' in stats['specialties']


# ═══════════════════════════════════════════════════════════════
# 10. ПРОИЗВОДИТЕЛЬНОСТЬ
# ═══════════════════════════════════════════════════════════════

class TestPerformance:
    def test_sha256_1000_reasonable(self):
        tasks = [{'type': 'sha256', 'data': f'x{i}'} for i in range(1000)]
        start = time.time()
        results = _SMALL_CLUSTER.compute_many(tasks)
        elapsed = time.time() - start
        assert len(results) == 1000
        assert elapsed < 10.0
    
    def test_tsp_50_cities_reasonable(self):
        random.seed(42)
        cities = [(random.random() * 100, random.random() * 100) for _ in range(50)]
        start = time.time()
        result = _SMALL_CLUSTER.solve_tsp(cities)
        elapsed = time.time() - start
        assert result['distance'] > 0
        assert elapsed < 5.0
    
    def test_grover_100k_reasonable(self):
        data = list(range(100000))
        start = time.time()
        result = _SMALL_CLUSTER.grover_search_parallel(data, 99999)
        elapsed = time.time() - start
        assert result['found'] is True
        assert elapsed < 5.0


# ═══════════════════════════════════════════════════════════════
# ЗАПУСК
# ═══════════════════════════════════════════════════════════════

if __name__ == '__main__':
    setup_fixtures()
    
    runner = TestRunner()
    success = runner.run_all(sys.modules[__name__])
    
    sys.exit(0 if success else 1)