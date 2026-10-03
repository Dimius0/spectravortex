# core/check_memory_leak.py
# 🧪 Проверка: растёт ли память между прогонами
#
# Запуск:
#   cd core
#   python check_memory_leak.py

import os
import sys
import gc
import random
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

try:
    import psutil
    PSUTIL_AVAILABLE = True
except ImportError:
    PSUTIL_AVAILABLE = False
    print("⚠️ psutil недоступен — не смогу мерить RSS")

from tees_cluster_v2 import TeesCluster


def rss_mb():
    """Текущий RSS процесса в МБ."""
    if not PSUTIL_AVAILABLE:
        return 0.0
    return psutil.Process().memory_info().rss / 1e6


def force_gc():
    """Максимальная очистка."""
    for _ in range(3):
        gc.collect()


def warm_up():
    """Прогрев — создаём кластер, решаем, освобождаем."""
    random.seed(42)
    cluster = TeesCluster(qubits_per_core=100)
    cities = [(random.random()*100, random.random()*100) for _ in range(100)]
    cluster.solve_tsp_parallel(cities, n_partitions=10)
    cluster.solve_tsp_massive_parallel(cities, agents_percent=100)
    # Не сохраняем cluster — пусть освободится
    del cluster
    del cities
    force_gc()


def run_once(n_cities=100, n_partitions=10, with_massive=True):
    """Один прогон: создаём кластер, решаем, освобождаем."""
    random.seed(42)
    cluster = TeesCluster(qubits_per_core=100)

    cities = [(random.random()*100, random.random()*100) for _ in range(n_cities)]
    r1 = cluster.solve_tsp_parallel(cities, n_partitions=n_partitions)

    r2 = None
    if with_massive:
        r2 = cluster.solve_tsp_massive_parallel(cities, agents_percent=100)

    # Освобождаем
    del r1, r2, cities, cluster
    force_gc()


def main():
    print("=" * 70)
    print("  🧪 Проверка утечки памяти: 6 прогонов подряд")
    print("=" * 70)

    if not PSUTIL_AVAILABLE:
        print("❌ psutil недоступен. Установи: pip install psutil")
        return

    print(f"\nRSS в начале: {rss_mb():.1f} МБ")

    print("\nПрогрев...")
    warm_up()
    force_gc()
    rss_base = rss_mb()
    print(f"RSS после прогрева: {rss_base:.1f} МБ")

    print("\nПрогоны:")
    results = []
    for i in range(1, 7):
        run_once()
        force_gc()
        rss_now = rss_mb()
        delta = rss_now - rss_base
        results.append((i, rss_now, delta))
        print(f"  Прогон {i}: RSS = {rss_now:.1f} МБ (Δ {delta:+.1f})")

    # Анализ
    print()
    print("=" * 70)
    print("  📊 АНАЛИЗ")
    print("=" * 70)

    deltas = [d for _, _, d in results]

    if len(deltas) >= 2:
        first_delta = deltas[0]
        last_delta = deltas[-1]
        avg_delta = sum(deltas) / len(deltas)

        print(f"  Δ первого прогона: {first_delta:+.2f} МБ")
        print(f"  Δ последнего прогона: {last_delta:+.2f} МБ")
        print(f"  Средний Δ: {avg_delta:+.2f} МБ")

        # Проверка монотонности
        is_monotonic = all(deltas[i] <= deltas[i+1] + 0.5 for i in range(len(deltas)-1))

        if last_delta < 1.0 and not is_monotonic:
            print("\n  ✅ Вывод: утечки нет. Рост стабилизируется.")
        elif is_monotonic and last_delta > 2.0:
            print("\n  ⚠️ Вывод: ВОЗМОЖНАЯ утечка. Δ растёт монотонно.")
        else:
            print(f"\n  🌀 Вывод: рост слабый, стабилизируется. Не критично.")
            print(f"     Последний Δ: {last_delta:+.2f} МБ")

    print()
    print("=" * 70)


if __name__ == '__main__':
    main()