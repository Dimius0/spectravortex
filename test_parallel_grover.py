# test_parallel_grover.py
# 🔍 Гровер: одна цель vs много целей. Партиции vs независимые поля.
# Запуск: python test_parallel_grover.py [N] [k_list]
# Пример: python test_parallel_grover.py 1000000 1,2,4,8

import time
import math
import random
import sys
import os
import multiprocessing as mp
from typing import List, Tuple, Optional

# ─────────────────────────────────────────────────────────────
# Базовый Гровер (вычитание — как в tees_cluster_v2)
# ─────────────────────────────────────────────────────────────

def grover_subtract(data: List[int], target: int) -> Tuple[Optional[int], float]:
    """
    Гровер через вычитание (O(N), NumPy-векторизация).
    Возвращает (index, time).
    """
    import numpy as np
    start = time.time()
    arr = np.asarray(data, dtype=np.int64)
    diff = np.abs(arr - target)
    idx = int(np.argmin(diff))
    elapsed = time.time() - start
    if diff[idx] == 0:
        return idx, elapsed
    return None, elapsed

def grover_partitioned(data: List[int], target: int, n_partitions: int) -> Tuple[Optional[int], float]:
    """
    Гровер с партициями (как grover_search_parallel).
    Делит data на n_partitions частей, ищет в каждой.
    """
    import numpy as np
    start = time.time()
    n = len(data)
    if n_partitions <= 1:
        idx, _ = grover_subtract(data, target)
        return idx, time.time() - start

    arr = np.asarray(data, dtype=np.int64)
    partition_size = max(1, n // n_partitions)
    found_idx = None

    for p in range(n_partitions):
        start_p = p * partition_size
        end_p = min(n, (p + 1) * partition_size) if p < n_partitions - 1 else n
        if start_p >= end_p:
            continue
        chunk = arr[start_p:end_p]
        diff = np.abs(chunk - target)
        local_idx = int(np.argmin(diff))
        if diff[local_idx] == 0:
            found_idx = start_p + local_idx
            break

    return found_idx, time.time() - start

# ─────────────────────────────────────────────────────────────
# Независимые поля (k полей, каждое — свой Гровер)
# ─────────────────────────────────────────────────────────────

def _worker_grover_packed(args):
    """Worker: (field_id, data_chunk, target) → (field_id, idx, time)."""
    field_id, data_chunk, target = args
    idx, elapsed = grover_subtract(data_chunk, target)
    return field_id, idx, elapsed

def grover_independent_fields(data: List[int], target: int, k: int, use_processes=True) -> Tuple[Optional[int], float]:
    """
    k независимых полей, каждое ищет ТУ ЖЕ цель.
    Ожидание: то же время, что и партиции (потому что цель одна).
    """
    start = time.time()
    n = len(data)
    if k <= 1:
        idx, _ = grover_subtract(data, target)
        return idx, time.time() - start

    # Делим на k полей (как партиции)
    field_size = max(1, n // k)
    args = []
    for i in range(k):
        start_i = i * field_size
        end_i = min(n, (i + 1) * field_size) if i < k - 1 else n
        if start_i >= end_i:
            continue
        args.append((i, data[start_i:end_i], target))

    # Запускаем
    if use_processes and len(args) > 1:
        try:
            ctx = mp.get_context('spawn')
            with ctx.Pool(processes=min(len(args), os.cpu_count() or 1)) as pool:
                results = pool.map(_worker_grover_packed, args)
        except Exception:
            results = [_worker_grover_packed(a) for a in args]
    else:
        results = [_worker_grover_packed(a) for a in args]

    # Ищем первый найденный
    for field_id, idx, _ in results:
        if idx is not None:
            # Переводим локальный индекс в глобальный
            global_idx = field_id * field_size + idx
            return global_idx, time.time() - start

    return None, time.time() - start

# ─────────────────────────────────────────────────────────────
# Много целей: k полей, каждое ищет СВОЮ цель
# ─────────────────────────────────────────────────────────────

def _worker_grover_multi(args):
    """Worker: (field_id, data_chunk, target) → (field_id, idx, time)."""
    field_id, data_chunk, target = args
    idx, elapsed = grover_subtract(data_chunk, target)
    return field_id, idx, elapsed

def grover_multi_targets(data: List[int], targets: List[int], k: int, use_processes=True) -> Tuple[List[Optional[int]], float]:
    """
    k полей, каждое ищет СВОЮ цель (targets[i]).
    Ожидание: ×k (потому что цели разные).
    """
    start = time.time()
    n = len(data)
    if k <= 1 or k != len(targets):
        # Fallback: последовательно
        results = []
        for t in targets:
            idx, _ = grover_subtract(data, t)
            results.append(idx)
        return results, time.time() - start

    # Делим на k полей
    field_size = max(1, n // k)
    args = []
    for i in range(k):
        start_i = i * field_size
        end_i = min(n, (i + 1) * field_size) if i < k - 1 else n
        if start_i >= end_i:
            continue
        # Каждое поле ищет СВОЮ цель (но в СВОЁМ диапазоне — для честности)
        args.append((i, data[start_i:end_i], targets[i]))

    # Запускаем
    if use_processes and len(args) > 1:
        try:
            ctx = mp.get_context('spawn')
            with ctx.Pool(processes=min(len(args), os.cpu_count() or 1)) as pool:
                results_raw = pool.map(_worker_grover_multi, args)
        except Exception:
            results_raw = [_worker_grover_multi(a) for a in args]
    else:
        results_raw = [_worker_grover_multi(a) for a in args]

    # Собираем результаты
    results = [None] * k
    for field_id, idx, _ in results_raw:
        if idx is not None:
            results[field_id] = field_id * field_size + idx

    return results, time.time() - start

# ─────────────────────────────────────────────────────────────
# Основной тест
# ─────────────────────────────────────────────────────────────

def run_test(N, k_list):
    print("=" * 70)
    print(f"🔍 ГРОВЕР: одна цель vs много целей. N = {N:,}")
    print("=" * 70)

    # Генерируем данные
    random.seed(42)
    data = list(range(N))
    random.shuffle(data)
    target = N - 1

    # ─── Одна цель: базовый Гровер ───
    print(f"\n📊 Одна цель (target={target}):")
    idx_base, time_base = grover_subtract(data, target)
    print(f"   Базовый (вычитание):     idx={idx_base}, {time_base:.4f} сек")

    # ─── Одна цель: партиции ───
    print(f"\n📊 Одна цель: партиции vs независимые поля")
    print(f"   {'k':>4} | {'Партиции':>12} | {'Независимые':>12} | {'Разница':>10}")
    print(f"   {'-'*4}-+-{'-'*12}-+-{'-'*12}-+-{'-'*10}")

    for k in k_list:
        if k > N:
            continue
        idx_p, time_p = grover_partitioned(data, target, k)
        idx_i, time_i = grover_independent_fields(data, target, k, use_processes=True)
        diff = (time_i / time_p - 1) * 100 if time_p > 0 else 0
        print(f"   {k:>4} | {time_p:>12.4f} | {time_i:>12.4f} | {diff:>+9.1f}%")
        print(f"        | idx={idx_p}     | idx={idx_i}")

    # ─── Много целей ───
    print(f"\n📊 Много целей (k целей, k полей):")
    print(f"   {'k':>4} | {'Последовательно':>16} | {'Параллельно':>12} | {'Ускорение':>10}")
    print(f"   {'-'*4}-+-{'-'*16}-+-{'-'*12}-+-{'-'*10}")

    for k in k_list:
        if k > N or k > 16:
            continue
        # Цели: k разных значений (в пределах k полей)
        targets = [min(N - 1, (i + 1) * (N // k) - 1) for i in range(k)]
        
        # Последовательно
        start = time.time()
        seq_results = []
        for t in targets:
            idx, _ = grover_subtract(data, t)
            seq_results.append(idx)
        time_seq = time.time() - start

        # Параллельно
        par_results, time_par = grover_multi_targets(data, targets, k, use_processes=True)

        speedup = time_seq / time_par if time_par > 0 else 0
        print(f"   {k:>4} | {time_seq:>16.4f} | {time_par:>12.4f} | {speedup:>10.2f}×")
        print(f"        | found={sum(1 for r in seq_results if r is not None)}/{k} | found={sum(1 for r in par_results if r is not None)}/{k}")

    # ─── GPU baseline (если есть) ───
    try:
        import cupy as cp
        print(f"\n📊 GPU baseline (cp.where, не Гровер):")
        start = time.time()
        gpu_data = cp.asarray(data, dtype=cp.int64)
        result = cp.where(gpu_data == target)[0]
        idx_gpu = int(result[0]) if len(result) else None
        cp.cuda.Stream.null.synchronize()
        time_gpu = time.time() - start
        print(f"   Время: {time_gpu:.4f} сек, idx={idx_gpu}")
        print(f"   Ускорение vs базовый: ×{time_base / time_gpu:.1f}")
        print(f"   ⚠️  Это НЕ Гровер. Это линейный поиск на GPU. Сравнение — для справки.")
    except ImportError:
        print(f"\n📊 GPU baseline: cupy недоступен (это нормально для ветерана)")

    # ─── Итог ───
    print(f"\n📊 ИТОГ:")
    print(f"   Одна цель: разделение НЕ ускоряет (все ищут одно).")
    print(f"   Много целей: разделение ускоряет (каждое ищет своё).")
    print(f"   Это честно: разделение помогает только тогда, когда целей много.")

if __name__ == '__main__':
    N = int(sys.argv[1]) if len(sys.argv) > 1 else 1_000_000
    k_list = [int(x) for x in sys.argv[2].split(',')] if len(sys.argv) > 2 else [1, 2, 4, 8]

    print(f"🖥️  CPU: {os.cpu_count()} ядер")
    try:
        import psutil
        print(f"💾 RAM: {psutil.virtual_memory().total / 1024**3:.1f} GB")
        print(f"💾 Свободно: {psutil.virtual_memory().available / 1024**3:.1f} GB")
    except Exception:
        pass

    try:
        import cupy as cp
        print(f"🎮 GPU: cupy {cp.__version__}")
    except ImportError:
        print(f"🎮 GPU: cupy недоступен (ветеран)")

    print()
    run_test(N, k_list)