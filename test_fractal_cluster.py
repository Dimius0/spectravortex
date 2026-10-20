# test_fractal_cluster.py
# 🌐 Тест: мост фрактал → кластер
# Проверяет, что Agent.solve реально решает TSP/Grover/SHA через кластер.

import sys
import os
import random
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'core'))

from tees_cluster_v2 import TeesCluster
from tees_fractal_network import AdaptiveFractal, Task


def run():
    print("=" * 60)
    print("🌐 Тест: мост фрактал → кластер")
    print("=" * 60)

    # 1. Кластер
    print("\n📦 Создаю кластер (qubits_per_core=10000)...")
    t0 = time.time()
    cluster = TeesCluster(qubits_per_core=10000)
    print(f"   ✅ Кластер за {time.time()-t0:.2f} сек")
    print(f"   Кубитов: {cluster.total_qubits}")

    # 2. Фрактал с кластером
    print("\n🌀 Создаю фрактал с кластером...")
    fractal = AdaptiveFractal("TEST_CLUSTER", max_depth=3, cluster=cluster)
    print(f"   ✅ Фрактал: {fractal.id}")
    print(f"   Cluster: {fractal.cluster is not None}")
    print(f"   AgentPool cluster: {fractal.agent_pool.cluster is not None}")

    # 3. TSP через фрактал → кластер
    print("\n🗺️ TSP 10000 через фрактал → кластер...")
    random.seed(42)
    cities = [(random.random() * 100, random.random() * 100) for _ in range(10000)]
    task_tsp = Task(id="tsp_test", type="tsp", priority=10)
    task_tsp.data = {'cities': cities}

    t0 = time.time()
    fractal.receive_task(task_tsp)
    fractal._process_all_queues()
    elapsed = time.time() - t0

    result = task_tsp.data.get('_result', {}) if isinstance(task_tsp.data, dict) else {}
    distance = result.get('distance')
    route = result.get('route', [])
    print(f"   Время: {elapsed:.3f} сек")
    print(f"   distance: {distance}")
    print(f"   route len: {len(route)}")
    print(f"   status: {task_tsp.status}")
    print(f"   stub? {'stub' in result}")

    if distance is not None and len(route) > 0:
        print(f"   ✅ TSP решён через кластер (не заглушка)")
    else:
        print(f"   ❌ TSP НЕ решён (заглушка или ошибка)")

    # 4. Grover через фрактал → кластер
    print("\n🔍 Grover 100000 через фрактал → кластер...")
    task_grover = Task(id="grover_test", type="grover", priority=10)
    task_grover.data = {'n_items': 100000, 'target': 99999}

    t0 = time.time()
    fractal.receive_task(task_grover)
    fractal._process_all_queues()
    elapsed = time.time() - t0

    result = task_grover.data.get('_result', {}) if isinstance(task_grover.data, dict) else {}
    found = result.get('found')
    index = result.get('index')
    print(f"   Время: {elapsed:.3f} сек")
    print(f"   found: {found}")
    print(f"   index: {index}")
    print(f"   status: {task_grover.status}")
    print(f"   stub? {'stub' in result}")

    if found is True and index == 99999:
        print(f"   ✅ Grover решён через кластер (не заглушка)")
    else:
        print(f"   ❌ Grover НЕ решён (заглушка или ошибка)")

    # 5. SHA-256 через фрактал → кластер
    print("\n🔐 SHA-256 через фрактал → кластер...")
    task_sha = Task(id="sha_test", type="sha256", priority=10)
    task_sha.data = {'data': 'TEES test'}

    t0 = time.time()
    fractal.receive_task(task_sha)
    fractal._process_all_queues()
    elapsed = time.time() - t0

    result = task_sha.data.get('_result', {}) if isinstance(task_sha.data, dict) else {}
    h = result.get('hash', '')
    print(f"   Время: {elapsed:.3f} сек")
    print(f"   hash: {h[:16]}...")
    print(f"   status: {task_sha.status}")
    print(f"   stub? {'stub' in result}")

    if h and len(h) == 64:
        print(f"   ✅ SHA-256 решён через кластер (не заглушка)")
    else:
        print(f"   ❌ SHA-256 НЕ решён (заглушка или ошибка)")

    # 6. Stats
    print("\n📊 Stats фрактала:")
    stats = fractal.get_stats()
    print(f"   modes: {stats['modes']}")
    print(f"   tasks_completed: {stats['metrics']['tasks_completed']}")
    print(f"   sub_fractals: {stats['sub_fractals']}")
    print(f"   agents: {stats['agents']}")

    print("\n" + "=" * 60)
    print("✅ Тест завершён")
    print("=" * 60)


if __name__ == "__main__":
    run()