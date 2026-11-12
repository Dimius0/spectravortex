# test_grover_boundaries_streams.py
# 🔍 Гровер: k зон в одном поле. Граница между точками (без перекрытия).
# Три сценария: цель в первой зоне, цель в последней, k целей.
# Сравнение: default stream (последовательно) vs разные streams (параллельно).
# Запуск: python test_grover_boundaries_streams.py [N_total] [k_list]
# Пример: python test_grover_boundaries_streams.py 100000000 1,2,4,8

import time
import sys
import os
from typing import Optional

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
# Зоны: граница между точками (без перекрытия)
# ─────────────────────────────────────────────────────────────

def get_zone_bounds(n_total, k, i):
    """
    Границы зоны i: [start, end) — точки start..end-1.
    Граница между точками: зона i кончается на end-1, зона i+1 начинается на end.
    Нет перекрытия.
    """
    zone_size = n_total // k
    start = i * zone_size
    end = (i + 1) * zone_size if i < k - 1 else n_total
    return start, end

# ─────────────────────────────────────────────────────────────
# GPU: один поиск (без зон)
# ─────────────────────────────────────────────────────────────

def gpu_one_search(field, target):
    """Один поиск по всему полю. field — уже на GPU."""
    import cupy as cp
    start = time.time()
    result = cp.where(field == target)[0]
    idx = int(result[0]) if len(result) > 0 else None
    cp.cuda.Stream.null.synchronize()
    return idx, time.time() - start

# ─────────────────────────────────────────────────────────────
# GPU: k зон, default stream (последовательно)
# ─────────────────────────────────────────────────────────────

def gpu_zones_sequential(field, n_total, k, target_zone):
    """
    k зон, каждая ищет свою цель (в конце зоны).
    Default stream: последовательно. Ранний выход на первой найденной.
    target_zone: 'first' | 'last' | 'all'
    """
    import cupy as cp
    start = time.time()
    found = []

    if target_zone == 'first':
        zones_to_check = [0]
    elif target_zone == 'last':
        zones_to_check = list(range(k))
    elif target_zone == 'all':
        zones_to_check = list(range(k))
    else:
        zones_to_check = list(range(k))

    for i in zones_to_check:
        s, e = get_zone_bounds(n_total, k, i)
        if s >= e:
            continue
        zone = field[s:e]  # view, не копия
        target_i = e - 1  # цель в конце зоны
        result = cp.where(zone == target_i)[0]
        if len(result) > 0:
            found.append((i, s + int(result[0])))
            if target_zone in ('first', 'last'):
                break  # ранний выход

    cp.cuda.Stream.null.synchronize()
    return found, time.time() - start

# ─────────────────────────────────────────────────────────────
# GPU: k зон, разные streams (параллельно)
# ─────────────────────────────────────────────────────────────

def gpu_zones_streams(field, n_total, k, target_zone):
    """
    k зон, каждая в своём stream. Параллельно на CUDA-ядрах.
    Собираем все найденные (если target_zone == 'all'),
    или первую найденную (если 'first'/'last').
    """
    import cupy as cp
    start = time.time()
    streams = [cp.cuda.Stream() for _ in range(k)]
    results = [None] * k
    events = [cp.cuda.Event() for _ in range(k)]

    def worker(i):
        s, e = get_zone_bounds(n_total, k, i)
        if s >= e:
            return
        zone = field[s:e]
        target_i = e - 1
        with streams[i]:
            result = cp.where(zone == target_i)[0]
            if len(result) > 0:
                results[i] = (i, s + int(result[0]))
            events[i].record(streams[i])

    # Запускаем всех (без break — чтобы увидеть параллелизм)
    for i in range(k):
        worker(i)

    # Ждём все
    cp.cuda.Stream.null.synchronize()

    found = [r for r in results if r is not None]
    return found, time.time() - start

# ─────────────────────────────────────────────────────────────
# Основной тест
# ─────────────────────────────────────────────────────────────

def run_test(N_total, k_list):
    print("=" * 80)
    print(f"🔍 ГРОВЕР: зоны в одном поле. Граница между точками (без перекрытия).")
    print(f"   N_total={N_total:,}")
    print("=" * 80)

    try:
        import cupy as cp
    except ImportError:
        print("❌ cupy недоступен. Тест только для GPU.")
        return

    ok, need_gb, free_gb = can_allocate_gpu(N_total)
    if not ok:
        print(f"⏭️  Пропуск: нужно ~{need_gb:.1f} GB, свободно {free_gb:.1f} GB")
        return

    # Создаём поле на GPU (вне замера)
    print(f"\n📊 Создание поля на GPU (N={N_total:,})...")
    t0 = time.time()
    field = cp.arange(N_total, dtype=cp.int64)
    cp.cuda.Stream.null.synchronize()
    print(f"   Готово за {time.time() - t0:.3f} сек")

    # ─── Без зон ───
    print(f"\n📊 Без зон (один поиск по всему полю):")
    idx_one, time_one = gpu_one_search(field, N_total - 1)
    print(f"   idx={idx_one}, {time_one:.4f} сек")

    # ─── Сценарий 1: цель в первой зоне ───
    print(f"\n📊 Сценарий 1: цель в ПЕРВОЙ зоне (ранний выход):")
    print(f"   {'k':>4} | {'default':>10} | {'streams':>10} | {'default ×':>10} | {'streams ×':>10}")
    print(f"   {'-'*4}-+-{'-'*10}-+-{'-'*10}-+-{'-'*10}-+-{'-'*10}")
    for k in k_list:
        if k > N_total:
            continue
        _, t_def = gpu_zones_sequential(field, N_total, k, 'first')
        _, t_str = gpu_zones_streams(field, N_total, k, 'first')
        sp_def = time_one / t_def if t_def > 0 else 0
        sp_str = time_one / t_str if t_str > 0 else 0
        print(f"   {k:>4} | {t_def:>10.4f} | {t_str:>10.4f} | {sp_def:>9.2f}× | {sp_str:>9.2f}×")

    # ─── Сценарий 2: цель в последней зоне ───
    print(f"\n📊 Сценарий 2: цель в ПОСЛЕДНЕЙ зоне (все зоны проверяются):")
    print(f"   {'k':>4} | {'default':>10} | {'streams':>10} | {'default ×':>10} | {'streams ×':>10}")
    print(f"   {'-'*4}-+-{'-'*10}-+-{'-'*10}-+-{'-'*10}-+-{'-'*10}")
    for k in k_list:
        if k > N_total:
            continue
        _, t_def = gpu_zones_sequential(field, N_total, k, 'last')
        _, t_str = gpu_zones_streams(field, N_total, k, 'last')
        sp_def = time_one / t_def if t_def > 0 else 0
        sp_str = time_one / t_str if t_str > 0 else 0
        print(f"   {k:>4} | {t_def:>10.4f} | {t_str:>10.4f} | {sp_def:>9.2f}× | {sp_str:>9.2f}×")

    # ─── Сценарий 3: k целей, каждая в своей зоне ───
    print(f"\n📊 Сценарий 3: k целей, каждая в своей зоне (все зоны ищут):")
    print(f"   {'k':>4} | {'default':>10} | {'streams':>10} | {'default ×':>10} | {'streams ×':>10}")
    print(f"   {'-'*4}-+-{'-'*10}-+-{'-'*10}-+-{'-'*10}-+-{'-'*10}")
    for k in k_list:
        if k > N_total:
            continue
        found_def, t_def = gpu_zones_sequential(field, N_total, k, 'all')
        found_str, t_str = gpu_zones_streams(field, N_total, k, 'all')
        sp_def = time_one / t_def if t_def > 0 else 0
        sp_str = time_one / t_str if t_str > 0 else 0
        print(f"   {k:>4} | {t_def:>10.4f} | {t_str:>10.4f} | {sp_def:>9.2f}× | {sp_str:>9.2f}×")
        print(f"        | found={len(found_def)}/{k} | found={len(found_str)}/{k}")

    # ─── Итог ───
    print(f"\n📊 ИТОГ (честно):")
    print(f"   Сценарий 1 (цель в первой зоне): ранний выход, не параллелизм.")
    print(f"   Сценарий 2 (цель в последней зоне): все зоны проверяются.")
    print(f"      - default stream: последовательно, время как без зон.")
    print(f"      - разные streams: параллельно, время должно быть меньше (×k).")
    print(f"   Сценарий 3 (k целей): все зоны ищут свои цели.")
    print(f"      - default stream: последовательно, время как без зон.")
    print(f"      - разные streams: параллельно, время должно быть меньше (×k).")
    print(f"   Если в сценарии 2/3 с разными streams время не падает — значит CUDA-ядра")
    print(f"   не параллелятся на этом GPU (или P106-100 не тянет k потоков).")

    # Освобождаем
    del field
    cp.get_default_memory_pool().free_all_blocks()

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
        print(f"   CUDA-ядер: {props['multiProcessorCount']} SM")
    except ImportError:
        print(f"🎮 GPU: cupy недоступен")

    print()
    run_test(N_total, k_list)