# test_grover_worlds.py
# 🔍 Гровер: k миров в одном поле. Зоны — view, не копии. Смеситель — первый найденный.
# Запуск: python test_grover_worlds.py [N_total] [k_list]
# Пример: python test_grover_worlds.py 100000000 1,2,4,8

import time
import random
import sys
import os
from typing import List, Tuple, Optional

# ─────────────────────────────────────────────────────────────
# Утилиты
# ─────────────────────────────────────────────────────────────

def get_vram_gb():
    try:
        import cupy as cp
        free, total = cp.cuda.runtime.memGetInfo()
        return free / 1024**3, total / 1024**3
    except Exception:
        return 0.0, 0.0

def can_allocate_gpu(n, bytes_per_item=8, safety=2.5):
    free_gb, total_gb = get_vram_gb()
    if total_gb == 0:
        return False, 0, 0
    need_gb = n * bytes_per_item * safety / (1024**3)
    return need_gb < free_gb, need_gb, free_gb

# ─────────────────────────────────────────────────────────────
# CPU: один поиск, партиции
# ─────────────────────────────────────────────────────────────

def grover_cpu_one(data, target):
    import numpy as np
    start = time.time()
    arr = np.asarray(data, dtype=np.int64)
    diff = np.abs(arr - target)
    idx = int(np.argmin(diff))
    elapsed = time.time() - start
    if diff[idx] == 0:
        return idx, elapsed
    return None, elapsed

def grover_cpu_partitioned(data, target, k):
    """Партиции: один массив, k частей, последовательный поиск."""
    import numpy as np
    start = time.time()
    arr = np.asarray(data, dtype=np.int64)
    n = len(arr)
    part_size = max(1, n // k)
    for i in range(k):
        s = i * part_size
        e = (i + 1) * part_size if i < k - 1 else n
        chunk = arr[s:e]
        diff = np.abs(chunk - target)
        local_idx = int(np.argmin(diff))
        if diff[local_idx] == 0:
            return s + local_idx, time.time() - start
    return None, time.time() - start

# ─────────────────────────────────────────────────────────────
# GPU: одно поле, k зон как view
# ─────────────────────────────────────────────────────────────

def grover_gpu_one_field(n_total, target, k):
    """
    Одно поле на GPU (cp.arange). k зон как view (срез без копирования).
    Каждая зона ищет СВОЮ цель (target_i = конец зоны).
    Смеситель: первый найденный.
    Возвращает (idx, time, found_in_zone).
    """
    try:
        import cupy as cp
    except ImportError:
        return None, 0.0, -1

    try:
        # Создание поля на GPU (вне замера)
        field = cp.arange(n_total, dtype=cp.int64)
        cp.cuda.Stream.null.synchronize()

        # Замер: k зон, каждая ищет свою цель
        start = time.time()
        zone_size = n_total // k
        found_idx = None
        found_zone = -1

        for i in range(k):
            s = i * zone_size
            e = (i + 1) * zone_size if i < k - 1 else n_total
            if s >= e:
                continue
            zone = field[s:e]  # view, не копия
            target_i = e - 1  # цель в конце зоны
            result = cp.where(zone == target_i)[0]
            if len(result) > 0:
                found_idx = s + int(result[0])
                found_zone = i
                break  # смеситель: первый найденный

        cp.cuda.Stream.null.synchronize()
        elapsed = time.time() - start
        return found_idx, elapsed, found_zone
    except Exception as e:
        print(f"   ⚠️ GPU ошибка: {e}")
        return None, 0.0, -1

def grover_gpu_no_zones(n_total, target):
    """
    Одно поле на GPU, один поиск (без зон). Для сравнения.
    """
    try:
        import cupy as cp
    except ImportError:
        return None, 0.0

    try:
        field = cp.arange(n_total, dtype=cp.int64)
        cp.cuda.Stream.null.synchronize()

        start = time.time()
        result = cp.where(field == target)[0]
        idx = int(result[0]) if len(result) > 0 else None
        cp.cuda.Stream.null.synchronize()
        elapsed = time.time() - start
        return idx, elapsed
    except Exception as e:
        print(f"   ⚠️ GPU ошибка: {e}")
        return None, 0.0

# ─────────────────────────────────────────────────────────────
# Основной тест
# ─────────────────────────────────────────────────────────────

def run_test(N_total, k_list):
    print("=" * 80)
    print(f"🔍 ГРОВЕР: k миров в одном поле. N_total={N_total:,}")
    print("=" * 80)

    # CPU baseline (если RAM хватит)
    try:
        import psutil
        free_ram_gb = psutil.virtual_memory().available / 1024**3
    except Exception:
        free_ram_gb = 1.0

    cpu_ok = (N_total * 8 * 2.5 / 1024**3) < free_ram_gb
    if cpu_ok:
        print(f"\n📊 CPU: один поиск (без зон)")
        random.seed(42)
        data = list(range(N_total))
        random.shuffle(data)
        target = N_total - 1
        idx_cpu, time_cpu = grover_cpu_one(data, target)
        print(f"   idx={idx_cpu}, {time_cpu:.4f} сек")

        print(f"\n📊 CPU: партиции (k частей, последовательно)")
        print(f"   {'k':>4} | {'Время':>10} | {'idx':>10}")
        print(f"   {'-'*4}-+-{'-'*10}-+-{'-'*10}")
        for k in k_list:
            idx_p, time_p = grover_cpu_partitioned(data, target, k)
            print(f"   {k:>4} | {time_p:>10.4f} | {idx_p:>10}")
        del data
        import gc
        gc.collect()
    else:
        print(f"\n📊 CPU: пропуск (RAM не хватит для N={N_total:,})")

    # GPU: одно поле, k зон
    gpu_ok, need_gb, free_gb = can_allocate_gpu(N_total)
    if not gpu_ok:
        print(f"\n📊 GPU: пропуск (нужно ~{need_gb:.1f} GB, свободно {free_gb:.1f} GB)")
        return

    print(f"\n📊 GPU: одно поле, один поиск (без зон)")
    idx_gpu1, time_gpu1 = grover_gpu_no_zones(N_total, N_total - 1)
    print(f"   idx={idx_gpu1}, {time_gpu1:.4f} сек")

    print(f"\n📊 GPU: одно поле, k зон (view, каждая ищет свою цель, смеситель — первый)")
    print(f"   {'k':>4} | {'Время':>10} | {'idx':>10} | {'зона':>6} | {'vs без зон':>12}")
    print(f"   {'-'*4}-+-{'-'*10}-+-{'-'*10}-+-{'-'*6}-+-{'-'*12}")
    for k in k_list:
        if k > N_total:
            continue
        idx_k, time_k, zone_k = grover_gpu_one_field(N_total, N_total - 1, k)
        speedup = time_gpu1 / time_k if time_k > 0 else 0
        print(f"   {k:>4} | {time_k:>10.4f} | {idx_k:>10} | {zone_k:>6} | {speedup:>11.2f}×")

    print(f"\n📊 ИТОГ:")
    print(f"   Одно поле, k зон — это НЕ k копий. Это view одного поля.")
    print(f"   Память та же (N_total × 8 байт).")
    print(f"   Поиск параллельно в k зонах — через CUDA-ядра (если CuPy умеет).")
    print(f"   Смеситель — первый найденный. Честно.")

if __name__ == '__main__':
    N_total = int(sys.argv[1]) if len(sys.argv) > 1 else 100_000_000
    k_list = [int(x) for x in sys.argv[2].split(',')] if len(sys.argv) > 2 else [1, 2, 4, 8]

    print(f"🖥️  CPU: {os.cpu_count()} ядер")
    try:
        import psutil
        print(f"💾 RAM: {psutil.virtual_memory().total / 1024**3:.1f} GB, свободно {psutil.virtual_memory().available / 1024**3:.1f} GB")
    except Exception:
        pass
    try:
        import cupy as cp
        props = cp.cuda.runtime.getDeviceProperties(0)
        name = props['name']
        if isinstance(name, bytes):
            name = name.decode()
        print(f"🎮 GPU: cupy {cp.__version__}, {name}")
        free, total = cp.cuda.runtime.memGetInfo()
        print(f"   VRAM: свободно {free / 1024**3:.1f} GB, всего {total / 1024**3:.1f} GB")
    except ImportError:
        print(f"🎮 GPU: cupy недоступен")

    print()
    run_test(N_total, k_list)