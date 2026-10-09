# test_memory_exchange.py
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.tees_cluster_v2 import TeesCluster

print("=" * 60)
print("  TEST: MemoryExchange v2.7")
print("=" * 60)

c = TeesCluster(qubits_per_core=7500)
print(f"\nВсего TSP: {len(c.tsp_qubits)}")
print(f"Свободно TSP: {c.available_qubits('tsp')}")

# Две резервации
reserved_a = c.reserve_qubits(100, 'tsp', 'contract_A')
reserved_b = c.reserve_qubits(200, 'tsp', 'contract_B')
print(f"\nРезервация A: {len(reserved_a)}")
print(f"Резервация B: {len(reserved_b)}")

# Статистика
print(f"\nСтатистика:")
stats = c.stats_reservations()
for key, val in stats.items():
    print(f"  {key}: {val}")

# Сериализация A
print(f"\nСериализация A:")
ser = c.serialize_reservation('contract_A')
for key, val in ser.items():
    print(f"  {key}: {val}")

# Освобождение
c.release_reservation('contract_A')
c.release_reservation('contract_B')
print(f"\nСвободно TSP после release: {c.available_qubits('tsp')}")

print("\n" + "=" * 60)