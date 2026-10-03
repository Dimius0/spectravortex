# core/check_tracemalloc.py

import os
import sys
import gc
import random
import tracemalloc

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from tees_cluster_v2 import TeesCluster


def force_gc():
    for _ in range(3):
        gc.collect()


def main():
    print("=" * 70)
    print("  🔍 tracemalloc — топ-15 приростов")
    print("=" * 70)

    # Прогрев
    print("\nПрогрев...")
    random.seed(42)
    c = TeesCluster(qubits_per_core=50)
    cities = [(random.random()*100, random.random()*100) for _ in range(500)]
    c.solve_tsp_massive_parallel(cities, agents_percent=100)
    del cities
    force_gc()

    tracemalloc.start()
    snap1 = tracemalloc.take_snapshot()

    # 10 прогонов
    for i in range(10):
        random.seed(42 + i)
        cities = [(random.random()*100, random.random()*100) for _ in range(500)]
        c.solve_tsp_massive_parallel(cities, agents_percent=100)
        del cities
        force_gc()

    snap2 = tracemalloc.take_snapshot()
    tracemalloc.stop()

    diff = snap2.compare_to(snap1, 'lineno')

    print("\nТОП-15 приростов:")
    print("-" * 70)

    total_our = 0
    total_other = 0

    for stat in diff[:15]:
        size_kb = stat.size_diff / 1024
        frame = stat.traceback[0] if stat.traceback else None
        filename = os.path.basename(frame.filename) if frame else "?"
        lineno = frame.lineno if frame else 0

        marker = "🔧" if "tees_cluster" in filename else "  "
        print(f"  {marker} {size_kb:+8.1f} КБ  {filename}:{lineno}")

        if "tees_cluster" in filename:
            total_our += stat.size_diff
        else:
            total_other += stat.size_diff

    print("-" * 70)
    print(f"  Наш код (tees_cluster): {total_our/1024:+.1f} КБ")
    print(f"  Остальное (инфра):      {total_other/1024:+.1f} КБ")
    print("=" * 70)

    if total_our < 100 * 1024:  # < 100 КБ
        print("\n  ✅ Наш код не течёт. Рост — инфраструктура (Numba, threading, psutil).")
    else:
        print(f"\n  ⚠️ Наш код даёт рост {total_our/1024:.1f} КБ — есть что искать.")

    print()


if __name__ == '__main__':
    main()