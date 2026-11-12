# test_grover_boundaries.py
# 🔍 Гровер: threads vs GPU vs границы VRAM.
# Запуск: python test_grover_boundaries.py [N_list] [k_list]
# Пример: python test_grover_boundaries.py 10000000,100000000 1,2,4,8

import time
import random
import sys
import os
import threading
from typing import List, Tuple, Optional

def get_ram_gb():
    try:
        import psutil
        return psutil.virtual_memory().available / (1024 ** 3)
    except Exception:
        return 1.0

def can_allocate(n, bytes_per_item=8, safety=3.0):
    need_gb = n * bytes_per_item * safety / (1024 ** 3)
    free_gb = get_ram_gb()
    return need_gb < free_gb, need_gb, free_gb

# ─────────────────────────────────────────────────────────────
# Гровер: базовый (NumPy, последовательный)
# ─────────────────────────────────────────────────────────────

def grover_subtract(data, target):
    import numpy as np
    start = time.time()
    arr = np.asarray(data, dtype=np.int64)
    diff = np.abs(arr - target)
    idx = int(np.argmin(diff))
    elapsed = time.time() - start
    if diff[idx] == 0:
        return idx, elapsed
    return None, elapsed

# ─────────────────────────────────────────────────────────────
# Гровер: threads
# ─────────────────────────────────────────────────────────────

def grover_threads(data, target, n_threads):
    import numpy as np
    start = time.time()
    n = len(data)
    if n_threads <= 1:
        idx, _ = grover_subtract(data, target)
        return idx, time.time() - start

    arr = np.asarray(data, dtype=np.int64)
    part_size = max(1, n // n_threads)
    results = [None] * n_threads
    lock = threading.Lock()

    def worker(tid):
        start_i = tid * part_size
        end_i = (tid + 1) * part_size if tid < n_threads - 1 else n
        if start_i >= end_i:
            return
        chunk = arr[start_i:end_i]
        diff = np.abs(chunk - target)
        local_idx = int(np.argmin(diff))
        if diff[local_idx] == 0:
            with lock:
                if results[tid] is None:
                    results[tid] = start_i + local_idx

    threads = []
    for tid in range(n_threads):
        t = threading.Thread(target=worker, args=(tid,))
        threads.append(t)
        t.start()
    for t in threads:
        t.join()

    for r in results:
        if r is not None:
            return r, time.time() - start
    return None, time.time() - start

# ─────────────────────────────────────────────────────────────
# GPU: с кэшированием (данные уже на GPU)
# ─────────────────────────────────────────────────────────────

def gpu_grover_cached(n, target):
    """
    GPU: данные уже на GPU (cp.arange). Копирование НЕ входит в замер.
    Возвращает (idx, time, peak_gpu_mb).
    """
    try:
        import cupy as cp
    except ImportError:
        return None, 0.0, 0

    try:
        # Очищаем пул
        cp.get_default_memory_pool().free_all_blocks()

        # Генерация на GPU (не входит в замер)
        data_gpu = cp.arange(n, dtype=cp.int64)
        cp.cuda.Stream.null.synchronize()

        # Замер только поиска
        start = time.time()
        result = cp.where(data_gpu == target)[0]
        idx = int(result[0]) if len(result) else None
        cp.cuda.Stream.null.synchronize()
        elapsed = time.time() - start

        # Пиковое использование GPU
        peak_mb = cp.get_default_memory_pool().used_bytes() / (1024 ** 2)

        # Освобождаем
        del data_gpu
        del result
        cp.get_default_memory_pool().free_all_blocks()

        return idx, elapsed, peak_mb
    except Exception as e:
        print(f"   ⚠️ GPU ошибка (N={n:,}): {e}")
        try:
            import cupy as cp
            cp.get_default_memory_pool().free_all_blocks()
        except Exception:
            pass
        return None, 0.0, 0

def gpu_vram_info():
    try:
        import cupy as cp
        free, total = cp.cuda.Device(0).mem_info
        return free / (1024**3), total / (1024**3)
    except Exception:
        return 0.0, 0.0

# ─────────────────────────────────────────────────────────────
# Поиск границ VRAM для GPU
# ─────────────────────────────────────────────────────────────

def find_gpu_boundary(target_free_gb=0.3):
    """
    Находит максимальный N, при котором cp.where ещё работает без OOM.
    Бинарный поиск по N.
    """
    try:
        import cupy as cp
    except ImportError:
        print("   ⚠️ cupy недоступен")
        return None

    free_gb, total_gb = gpu_vram_info()
    print(f"\n🎮 VRAM: свободно {free_gb:.1f} GB, всего {total_gb:.1f} GB")

    # Начальные границы
    low = 1_000_000        # 1M — точно влезает
    high = 1_000_000_000   # 1B — точно не влезает (8 GB)

    # Проверяем, что high не влезает
    print(f"   Проверка границ (low={low:,}, high={high:,})...")

    # Бинарный поиск
    best = low
    iterations = 0
    max_iterations = 10

    while high - low > 10_000_000 and iterations < max_iterations:
        iterations += 1
        mid = (low + high) // 2
        print(f"   [{iterations}] N={mid:,}...", end=" ")

        idx, elapsed, peak_mb = gpu_grover_cached(mid, mid - 1)

        if idx is not None:
            print(f"✅ (время {elapsed:.4f} сек, пик {peak_mb:.0f} MB)")
            best = mid
            low = mid
        else:
            print(f"❌ OOM")
            high = mid

    return best

# ─────────────────────────────────────────────────────────────
# Основной тест
# ─────────────────────────────────────────────────────────────

def run_grover_threads_test(N):
    print("\n" + "=" * 80)
    print(f"🔍 ГРОВЕР: threads для N={N:,}")
    print("=" * 80)

    ok, need_gb, free_gb = can_allocate(N, bytes_per_item=8, safety=2.5)
    if not ok:
        print(f"⏭️  Пропуск: нужно ~{need_gb:.1f} GB, свободно {free_gb:.1f} GB")
        return

    random.seed(42)
    data = list(range(N))
    random.shuffle(data)
    target = N - 1

    idx_base, time_base = grover_subtract(data, target)
    print(f"\n📊 Базовый: idx={idx_base}, {time_base:.4f} сек")

    print(f"\n📊 Threads:")
    print(f"   {'k':>4} | {'Время':>10} | {'vs базовый':>12} | {'idx':>10}")
    print(f"   {'-'*4}-+-{'-'*10}-+-{'-'*12}-+-{'-'*10}")
    for k in [1, 2, 4, 8]:
        idx_t, time_t = grover_threads(data, target, k)
        speedup = time_base / time_t if time_t > 0 else 0
        print(f"   {k:>4} | {time_t:>10.4f} | {speedup:>11.2f}× | {idx_t:>10}")

    del data
    import gc
    gc.collect()

def run_gpu_test(N):
    print("\n" + "=" * 80)
    print(f"🎮 GPU: N={N:,}")
    print("=" * 80)

    free_gb, total_gb = gpu_vram_info()
    print(f"   VRAM: свободно {free_gb:.1f} GB, всего {total_gb:.1f} GB")

    idx_gpu, time_gpu, peak_mb = gpu_grover_cached(N, N - 1)
    if idx_gpu is not None:
        print(f"   ✅ Время: {time_gpu:.4f} сек, idx={idx_gpu}, пик {peak_mb:.0f} MB")
        print(f"   ⚠️  Это НЕ Гровер. Это линейный поиск на GPU (с кэшированием).")
    else:
        print(f"   ❌ OOM или ошибка")

def main():
    # Парсим аргументы
    if len(sys.argv) > 1:
        N_list = [int(x) for x in sys.argv[1].split(',')]
    else:
        N_list = [10_000_000, 100_000_000]

    if len(sys.argv) > 2:
        k_list = [int(x) for x in sys.argv[2].split(',')]
    else:
        k_list = [1, 2, 4, 8]

    print(f"🖥️  CPU: {os.cpu_count()} ядер")
    try:
        import psutil
        print(f"💾 RAM: {psutil.virtual_memory().total / 1024**3:.1f} GB, свободно {psutil.virtual_memory().available / 1024**3:.1f} GB")
    except Exception:
        pass
    try:
        import cupy as cp
        print(f"🎮 GPU: cupy {cp.__version__}")
        free, total = cp.cuda.Device(0).mem_info
        print(f"   VRAM: свободно {free / 1024**3:.1f} GB, всего {total / 1024**3:.1f} GB")
        try:
            props = cp.cuda.runtime.getDeviceProperties(0)
            print(f"   Устройство: {props['name']}")
        except Exception:
            print(f"   Устройство: (имя недоступно в cupy {cp.__version__})")    
    except ImportError:
        print(f"🎮 GPU: cupy недоступен")

    print(f"\n📋 N: {[f'{n:,}' for n in N_list]}")
    print(f"📋 k: {k_list}")

    # 1. Threads для больших N
    for N in N_list:
        if N <= 10_000_000:  # threads только для N <= 10M (для 100M — RAM не хватит на ветеране)
            run_grover_threads_test(N)
        else:
            print(f"\n⏭️  Threads для N={N:,}: пропуск (RAM не хватит)")

    # 2. GPU для больших N
    for N in N_list:
        run_gpu_test(N)

    # 3. Границы VRAM
    print("\n" + "=" * 80)
    print("🎮 ПОИСК ГРАНИЦ VRAM (бинарный поиск)")
    print("=" * 80)
    boundary = find_gpu_boundary()
    if boundary:
        print(f"\n📊 Максимальный N для GPU: {boundary:,}")
        print(f"   Это ~{boundary * 8 / (1024**3):.1f} GB данных на GPU")
        print(f"   Плюс промежуточный массив ~{boundary * 8 / (1024**3):.1f} GB")
        print(f"   Итого ~{boundary * 16 / (1024**3):.1f} GB пиково")

if __name__ == '__main__':
    main()