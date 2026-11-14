# core/tees_limits.py
# 🎯 Границы использования решателей (адаптивно от железа)

import os


def get_hardware_limits():
    """Адаптивно от RAM и cores."""
    try:
        import psutil
        free_gb = psutil.virtual_memory().available / (1024 ** 3)
    except ImportError:
        free_gb = 1.0
    cores = os.cpu_count() or 1

    return {
        'tsp_qubit_max': 10000,              # NN + 2-opt (точность) до 10K
        'zmeyka_max': 1000000 * cores,        # змея (скорость) до 1M × cores
        'efc_max': 100000 * cores,            # EFC (пропускная) до 100K × cores
        'focus_size': 3,                      # O(3) фикс
        'focus_swap': 30,                     # 10× фокус
        'free_gb': free_gb,
        'cores': cores,
    }


def get_solver(task_type, n, hardware=None, beacon_id=None):
    """Адаптивно: какой решатель для задачи.
    🧪 v3.4: для grover — читаем профиль (gpu_linear_max_n).
    beacon_id — если передан, читаем профиль этого узла; иначе — дефолт.
    """
    if hardware is None:
        hardware = get_hardware_limits()

    if task_type == 'tsp':
        if n < hardware['tsp_qubit_max']:
            return 'tsp_qubit'
        elif n < hardware['zmeyka_max']:
            return 'zmeyka'
        else:
            return 'efc'

    elif task_type == 'grover':
        # 🧪 v3.4: адаптивно от профиля (GPU-кэш, если есть).
        # Если n > gpu_linear_max_n, но можно разбить на зоны (ZONE_SIZE=200M)
        # и зона влезает в VRAM — тоже grover_gpu_cache (с зонами).
        try:
            from core.tees_profiler import load_profile
            bid = beacon_id or 'default'
            profile = load_profile(beacon_id=bid)
            if profile:
                limits = profile.get('limits', {})
                gpu_max_n = limits.get('gpu_linear_max_n', 0)
                if gpu_max_n and n <= gpu_max_n:
                    return 'grover_gpu_cache'
                # 🧪 v3.4: зоны (200M) — если gpu_max_n > 0 (GPU есть)
                ZONE_SIZE = 200_000_000
                if gpu_max_n and n > gpu_max_n:
                    # Есть ли GPU с VRAM >= ZONE_SIZE * 4 байт?
                    # (gpu_linear_max_n уже учитывает VRAM — если > 0, значит VRAM есть)
                    # Зона 200M * 4 байт = 800 MB. Если gpu_max_n >= 200M — влезет.
                    if gpu_max_n >= ZONE_SIZE:
                        return 'grover_gpu_cache'  # с зонами
        except Exception:
            pass
        return 'grover_cpu'