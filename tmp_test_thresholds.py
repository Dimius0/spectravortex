from core.tees_tsp_hybrid import TSPQubitHybrid
import random
import time
import math

random.seed(42)

q = TSPQubitHybrid()

# Тонкая сетка вокруг порогов
Ns = [3, 5, 10, 50, 100, 200, 500, 700, 1000, 1500, 2000, 3000, 5000, 10000, 20000, 50000, 100000]
results = []

for n in Ns:
    cities = [(random.random()*10000, random.random()*10000) for _ in range(n)]
    t0 = time.time()
    route, dist = q.solve_tsp(cities)
    t = time.time() - t0
    results.append((n, t, dist))
    print(f"N={n}: time={t:.4f}, dist={dist:.2f}")

# === Анализ ===
print("\n=== Степень α ===")
for i in range(1, len(results)):
    n1, t1, _ = results[i-1]
    n2, t2, _ = results[i]
    if t1 > 0 and t2 > 0 and n1 > 0 and n2 > 0:
        alpha = (math.log(t2) - math.log(t1)) / (math.log(n2) - math.log(n1))
        print(f"N={n1}→{n2}: α={alpha:.3f}")

# В tmp_test_thresholds.py
# Смотрим: какой метод использовался
import sys
sys.path.insert(0, '.')
from core.tees_tsp_hybrid import TSPQubitHybrid

q = TSPQubitHybrid()

print(f"THRESHOLD_MIN = {q.THRESHOLD_MIN}")
print(f"THRESHOLD_MAX = {q.THRESHOLD_MAX}")
print(f"MAX_GROUP_SIZE = {q.MAX_GROUP_SIZE}")        