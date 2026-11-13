# core/tees_profiler.py
# 🧪 Профилировщик узла: 5-10 сек тестов при старте, файл профиля, HARDWARE_PROFILE.
# Опирается на замеры: P106-100 (k=2, N=100K), P40 (k=10), V100 (k=10-30).
#
# Изменения v2 (Алиса, 2026-11-13):
#   - синхронизация стримов через CUDA-события;
#   - time.time() -> time.perf_counter();
#   - замеры: 3 повтора, медиана;
#   - max_k измеренным свипом k=1..10;
#   - gpu_linear_max_n из свободной VRAM + точечная проба;
#   - атомарная запись профиля (tmp + replace) + schema_version.
#
# Изменения v3 (DeepSeek, 2026-11-14):
#   - добавлен _profile_fractal_network: меряет фрактальный нетворк
#     (режимы reflex/learn/skill, циркуляция, вихрь) — то, что реально
#     работает в поле, а не отдельные решалки;
#   - в профиль добавлено поле fractal_network с честной пометкой measured;
#   - choose_solver оставлен как fallback для простых случаев;
#   - в профиле явно видно, что мерялось: fractal_network или choose_solver.
#
# Изменения v3.1 (DeepSeek, 2026-11-14):
#   - исправлен Event(enable_timing=True) -> Event() (cupy API, не cuda-python);
#   - исправлен int(o) -> int(o.item()) для 0-мерных массивов (DeprecationWarning);
#   - добавлен адаптивный блок GPU-тестов: если cupy нет или Event() не работает —
#     GPU-тесты пропускаются, а не крашат весь профилировщик;
#   - схема v3.1 (schema_version = 3).
#
# Изменения v3.2 (Алиса, 2026-11-14) — адаптивность свипа:
#   - исправлен критерий свипа: ratio >= threshold (ratio ≈ 1.0 — параллелизм,
#     ratio ≈ 1/k — последовательно); старый 0.7*k требовал невозможного;
#   - порог адаптивный: threshold = max(0.5, 1 - conf*noise);
#   - spread (разброс повторов) пишется в профиль;
#   - schema_version = 4.
#
# Изменения v3.3 (Алиса, 2026-11-14) — поверхность зон + трассировка свипа:
#   - свип пишет ПОЛНУЮ историю проб (probes): k, ratio, threshold, noise,
#     passed — видно, на каких доказательствах стоит max_k;
#   - добавлен свип по зонам: 50K / 100K / 500K при k=1,2,4 (repeats=5) —
#     граница параллелизма это ПОВЕРХНОСТЬ «зона × миры», а не одна строчка;
#   - в limits пишутся данные зоны с лучшим подтверждённым max_k*zone_size;
#   - gpu_linear: добавлен прогрев и spread (сейчас замер дрожит 6x между
#     прогонами: 0.0021 / 0.0122 при одной и той же карте);
#   - schema_version = 5 (добавились probes, поверхность, spread).
#
# Изменения v3.4 (Алиса, 2026-11-14) — тяжёлый кернел + калибровка пола:
#   - в _profile_gpu_parallelism добавлен параметр heavy (внутренних итераций
#     на элемент). heavy=1 — лёгкий кернел (пол WDDM маскирует всё);
#     heavy=10_000 — тяжёлый, как в ручных замерах 2026-11-12
#     (P106: k=2, 100K -> 1.98x к последовательности, ratio ~= 1.0);
#   - добавлен _profile_gpu_overhead: калибровка пола измерения
#     (пустой кернел в том же конвейере: стримы + deviceSynchronize + события);
#   - _find_max_parallel_k прокидывает heavy в кернел;
#   - _find_parallel_surface: зоны 100K/500K/2M (50K убрана — работа ниже пола),
#     heavy=10_000 по умолчанию, перед свипом калибруется пол;
#   - ИСПРАВЛЕН баг v3.3 в _profile_gpu_linear: неверная распаковка
#     _gpu_timed (он возвращает (время, результат), а once() — (время, idx));
#     в профиле это выглядело как "idx": [0.0022, 9999999]. Замер возвращён
#     к собственным событиям once(); прогрев и spread оставлены;
#   - точность GPU-времён: round(sec, 6) вместо round(sec, 4)
#     (0.1 мс квантование при замерах 0.4–0.7 мс — до 25% погрешности);
#   - схема v3.4 (schema_version = 6).


import json
import os
import statistics
import time
from pathlib import Path
from typing import Dict, Optional

SCHEMA_VERSION = 6   # ← ИЗМЕНЕНО v3.4: тяжёлый кернел (heavy) + калибровка пола + 6 знаков

# ─────────────────────────────────────────────────────────────
# Утилиты
# ─────────────────────────────────────────────────────────────

def _get_cpu_info():
    """Ядра, RAM."""
    cores = os.cpu_count() or 1
    try:
        import psutil
        ram_gb = psutil.virtual_memory().total / (1024 ** 3)
    except Exception:
        ram_gb = 4.0
    return cores, ram_gb

def _get_gpu_info():
    """GPU: имя, SM, VRAM (всего/свободно). Если cupy нет — None."""
    try:
        import cupy as cp
        props = cp.cuda.runtime.getDeviceProperties(0)
        name = props['name']
        if isinstance(name, bytes):
            name = name.decode()
        sm = props['multiProcessorCount']
        free, total = cp.cuda.runtime.memGetInfo()
        return {
            'name': name,
            'sm': sm,
            'vram_gb': round(total / (1024 ** 3), 1),
            'vram_free_gb': round(free / (1024 ** 3), 1),
        }
    except Exception:
        return None

def _median_of(repeats: int, fn):
    """Прогон fn repeats раз, вернуть медиану времени (сек) и последний результат."""
    times, last = [], None
    for _ in range(repeats):
        r = fn()
        if r is None:
            return None, None
        times.append(r[0])
        last = r[1]
    return statistics.median(times), last

# ─────────────────────────────────────────────────────────────
# Замер GPU через CUDA-события
# ─────────────────────────────────────────────────────────────

def _gpu_timed(fn):
    """Запустить fn() на GPU, вернуть (сек, результат). Ждёт ВСЕ стримы."""
    try:
        import cupy as cp
    except ImportError:
        return None, None
    start = cp.cuda.Event()
    stop = cp.cuda.Event()
    start.record()
    result = fn()
    cp.cuda.runtime.deviceSynchronize()
    stop.record()
    stop.synchronize()
    return cp.cuda.get_elapsed_time(start, stop) / 1000.0, result

# ─────────────────────────────────────────────────────────────
# Тесты профилировщика (короткие, 5-10 сек суммарно)
# ─────────────────────────────────────────────────────────────

def _profile_cpu_grover(n=10_000_000, repeats=3):
    """CPU: Гровер (вычитание) на N=10M. Медиана из repeats."""
    import numpy as np

    def once():
        arr = np.arange(n, dtype=np.int64)
        target = n - 1
        t0 = time.perf_counter()
        diff = np.abs(arr - target)
        idx = int(np.argmin(diff))
        return time.perf_counter() - t0, idx

    sec, idx = _median_of(repeats, once)
    return {'n': n, 'sec': round(sec, 4) if sec else 0.0, 'idx': idx}

def _profile_cpu_zmeyka(n=200_000, repeats=3):
    """CPU: змея на N=200K (малый N, чтобы профилировка была быстрой)."""
    import numpy as np
    import math

    def once():
        rng = np.random.default_rng(42)
        pts = rng.random((n, 2), dtype=np.float64) * 100.0
        t0 = time.perf_counter()
        xs, ys = pts[:, 0], pts[:, 1]
        area = max(1e-9, (xs.max() - xs.min()) * (ys.max() - ys.min()))
        cell = max(1e-9, math.sqrt(area / n))
        order = np.lexsort((xs + ys, xs,
                            np.floor((ys - ys.min()) / cell).astype(np.int64),
                            np.floor((xs - xs.min()) / cell).astype(np.int64)))
        route = pts[order]
        return time.perf_counter() - t0, len(route)

    sec, rlen = _median_of(repeats, once)
    return {'n': n, 'sec': round(sec, 4) if sec else 0.0,
            'route_len': rlen, 'extrapolated': True}

def _profile_gpu_parallelism(zone_size=100_000, k=2, repeats=3, heavy=1):
    """GPU: k кернелов в k стримах. Время — через CUDA-события.
    heavy: внутренних итераций на элемент. heavy=1 — лёгкий кернел (пол
    маскирует всё); heavy=10_000 — тяжёлый, как в ручных замерах
    2026-11-12 (P106: k=2, 100K -> 1.98x к последовательности).
    ← ИЗМЕНЕНО v3.4: точность 6 знаков (раньше round(4) давал
    квантование 0.1 мс при замерах 0.4–0.7 мс)."""
    try:
        import cupy as cp
    except ImportError:
        return {'k': k, 'zone_size': zone_size, 'sec': 0.0, 'spread': 1.0,
                'parallel': False}

    kernel = cp.RawKernel(r"""
    extern "C" __global__
    void sum_kernel(const int* data, long long* out, int n, int heavy) {
        int idx = blockIdx.x * blockDim.x + threadIdx.x;
        int stride = gridDim.x * blockDim.x;
        long long s = 0;
        for (int i = idx; i < n; i += stride) {
            int v = data[i];
            for (int j = 0; j < heavy; ++j) v = v * 1103515245 + 12345;
            s += v;
        }
        if (threadIdx.x == 0 && blockIdx.x == 0) out[0] += s;
    }
    """, 'sum_kernel')

    streams = [cp.cuda.Stream() for _ in range(k)]
    data_list = [cp.arange(zone_size, dtype=cp.int32) + i * zone_size for i in range(k)]
    out_list = [cp.zeros(1, dtype=cp.int64) for _ in range(k)]

    def once():
        for o in out_list:
            o.fill(0)
        block = 256
        grid = min((zone_size + block - 1) // block, 1024)
        for i in range(k):
            with streams[i]:
                kernel((grid,), (block,), (data_list[i], out_list[i], zone_size, heavy))
        return 0.0, [int(o.item()) for o in out_list]

    _gpu_timed(once)  # прогрев
    times = []
    for _ in range(repeats):
        s2, _ = _gpu_timed(once)
        times.append(s2)
    sec = statistics.median(times)
    spread = (max(times) - min(times)) / sec if sec > 0 else 1.0

    for d in data_list:
        del d
    for o in out_list:
        del o
    cp.get_default_memory_pool().free_all_blocks()
    return {'k': k, 'zone_size': zone_size, 'sec': round(sec, 6),
            'spread': round(spread, 3), 'parallel': True}

def _profile_gpu_overhead(k_list=(1, 2, 4), repeats=7):
    """← НОВОЕ v3.4: калибровка пола измерения.
    Пустой кернел в ТОМ ЖЕ конвейере (стримы, deviceSynchronize, события).
    Это весь «нулевой» уровень замера. Диагностика, не критерий:
    на тяжёлом кернеле (heavy=10_000) пол становится несущественным,
    но теперь мы ЗНАЕМ, сколько он весит, а не угадываем."""
    try:
        import cupy as cp
    except ImportError:
        return {'measured': False}
    empty = cp.RawKernel(r"""
    extern "C" __global__
    void empty_kernel() {}
    """, 'empty_kernel')
    out = {'measured': True, 'k': {}}
    for k in k_list:
        streams = [cp.cuda.Stream() for _ in range(k)]

        def once():
            for s in streams:
                with s:
                    empty((1,), (32,), ())

        once()  # прогрев
        times = []
        for _ in range(repeats):
            s, _ = _gpu_timed(once)
            if s is not None:
                times.append(s)
        med = statistics.median(times) if times else 0.0
        spread = (max(times) - min(times)) / med if (times and med > 0) else 1.0
        out['k'][str(k)] = {'sec': round(med, 6), 'spread': round(spread, 3)}
        for st in streams:
            del st
    return out            

def _find_max_parallel_k(zone_size=100_000, k_list=(1, 2, 4),
                         repeats=5, conf=3.0, heavy=1):
    """Свип с адаптивным порогом и историей проб (probes — как в v3.3).
    ← ИЗМЕНЕНО v3.4: параметр heavy прокидывается в кернел."""
    base = _profile_gpu_parallelism(zone_size, k=1, repeats=repeats, heavy=heavy)
    if not base.get('parallel') or base['sec'] <= 0:
        return {'max_k': 1, 'ratio': 1.0, 'zone_size': zone_size,
                'measured': False, 'note': 'база не замерилась'}

    best_k, best_ratio = 1, 1.0
    last = {}
    threshold, noise = 1.0, base.get('spread', 0.0)
    best_probe = None
    probes = []

    for k in k_list[1:]:
        t = _profile_gpu_parallelism(zone_size, k=k, repeats=repeats, heavy=heavy)
        last = t
        if not t.get('parallel') or t['sec'] <= 0:
            break
        ratio = base['sec'] / t['sec']
        noise = max(base.get('spread', 0.0), t.get('spread', 0.0))
        threshold = max(0.5, 1.0 - conf * noise)
        passed = ratio >= threshold
        probes.append({
            'k': k,
            'sec': t['sec'],
            'ratio': round(ratio, 2),
            'threshold': round(threshold, 2),
            'noise': round(noise, 3),
            'passed': passed,
        })
        if passed:
            best_k, best_ratio = k, ratio
            best_probe = probes[-1]
        else:
            break

    return {'max_k': best_k, 'ratio': round(best_ratio, 2),
            'zone_size': zone_size, 'measured': True,
            'k_list': list(k_list), 'last_probe': last,
            'probes': probes,
            'threshold_at_best': (best_probe or {}).get('threshold', 1.0),
            'noise_at_best': (best_probe or {}).get('noise', 0.0)}

def _find_parallel_surface(zone_sizes=(100_000, 500_000, 2_000_000),
                           k_list=(1, 2, 4), repeats=5, conf=3.0,
                           heavy=10_000):
    """← ИЗМЕНЕНО v3.4:
    - зоны 100K/500K/2M (50K убрана: работа там заведомо ниже пола);
    - heavy=10_000 — тот же тяжёлый кернел, что в ручных замерах:
      работа >> накладок, пол перестаёт маскировать правду;
    - перед свипом калибруется пол (_profile_gpu_overhead)."""
    overhead = _profile_gpu_overhead(k_list=k_list)
    surface = {
        'measured': True,
        'zone_sizes': list(zone_sizes),
        'k_list': list(k_list),
        'repeats': repeats,
        'conf': conf,
        'heavy': heavy,
        'overhead': overhead,
        'zones': {},
    }
    best_key, best_score = None, 0
    for zs in zone_sizes:
        try:
            r = _find_max_parallel_k(zone_size=zs, k_list=k_list,
                                     repeats=repeats, conf=conf, heavy=heavy)
        except Exception as e:
            r = {'measured': False, 'error': str(e)}
        surface['zones'][str(zs)] = r
        if r.get('measured') and r.get('ratio', 0) > 0:
            score = r['max_k'] * zs * min(r['ratio'], 1.0)
            if score > best_score:
                best_score, best_key = score, str(zs)
    surface['best_zone'] = best_key
    return surface

def _profile_gpu_linear(n=10_000_000, repeats=3):
    """GPU: линейный поиск (кэш) на N=10M.
    ← ИСПРАВЛЕНО v3.4: баг v3.3 — неверная распаковка _gpu_timed
    (он возвращает (время, результат), а once() — (время, idx));
    в профиле это выглядело как "idx": [0.0022, 9999999]. Замер
    возвращён к собственным событиям once(); прогрев и spread оставлены."""
    try:
        import cupy as cp
    except ImportError:
        return {'n': n, 'sec': 0.0, 'idx': None}

    def once():
        data = cp.arange(n, dtype=cp.int64)
        target = n - 1
        t0 = cp.cuda.Event()
        t1 = cp.cuda.Event()
        t0.record()
        result = cp.where(data == target)[0]
        cp.cuda.runtime.deviceSynchronize()
        t1.record()
        t1.synchronize()
        idx = int(result[0].item()) if len(result) else None
        del data
        cp.get_default_memory_pool().free_all_blocks()
        return cp.cuda.get_elapsed_time(t0, t1) / 1000.0, idx

    once()  # прогрев
    times, idx_last = [], None
    for _ in range(repeats):
        s, idx = once()
        times.append(s)
        idx_last = idx
    sec = statistics.median(times)
    spread = (max(times) - min(times)) / sec if sec > 0 else 1.0
    return {'n': n, 'sec': round(sec, 6), 'spread': round(spread, 3),
            'idx': idx_last}

def _estimate_gpu_linear_max_n(probe_n=100_000_000):
    """Оценка max N из свободной VRAM + точечная проба."""
    try:
        import cupy as cp
    except ImportError:
        return {'max_n': 0, 'source': 'none'}
    free, _ = cp.cuda.runtime.memGetInfo()
    est = int(free * 0.85 / (8 * 2))
    try:
        data = cp.arange(min(est, probe_n), dtype=cp.int64)
        cp.where(data == 0)
        cp.cuda.runtime.deviceSynchronize()
        del data
        cp.get_default_memory_pool().free_all_blocks()
        return {'max_n': est, 'source': 'vram_formula+probe',
                'probe_n': min(est, probe_n)}
    except Exception:
        est2 = int(est * 0.8)
        return {'max_n': est2, 'source': 'vram_formula_oom_fallback'}

# ─────────────────────────────────────────────────────────────
# Фрактальный нетворк (v3) — то, что реально работает в поле
# ─────────────────────────────────────────────────────────────

def _profile_fractal_network(n=100_000, repeats=3):
    """
    Меряет фрактальный нетворк (AdaptiveFractal) в трёх режимах:
    reflex, learn, skill. Плюс циркуляция и вихрь.

    Если импорт не удался — возвращает measured: False.
    """
    try:
        from core.tees_fractal_network import AdaptiveFractal, Task
    except ImportError:
        return {'measured': False, 'note': 'tees_fractal_network не найден'}

    import uuid

    def make_task(task_type='tsp', n_items=n, priority=10):
        if task_type == 'tsp':
            import random
            random.seed(42)
            cities = [(random.random() * 100, random.random() * 100) for _ in range(n_items)]
            return Task(
                id=f"prof_{uuid.uuid4().hex[:8]}",
                type='tsp',
                priority=priority,
                data={'cities': cities, '_solver': 'zmeyka'},
            )
        else:
            return Task(
                id=f"prof_{uuid.uuid4().hex[:8]}",
                type=task_type,
                priority=priority,
                data={'n_items': n_items},
            )

    results = {
        'measured': True,
        'n': n,
        'modes': {},
        'circulation': {},
        'vortex': {},
    }

    # 1. Три режима: reflex (priority >= 100), learn (по умолчанию), skill
    for mode_name, priority in [('reflex', 100), ('learn', 10), ('skill', 10)]:
        try:
            fractal = AdaptiveFractal(
                f"prof_{mode_name}_{uuid.uuid4().hex[:6]}",
                max_depth=2,
            )
            if mode_name == 'skill':
                try:
                    fractal.skill_index.put(
                        {'type': 'tsp', 'n_items': n},
                        {'action': {'cell_size_factor': 1.5, 'threads': 2}},
                    )
                except Exception:
                    pass

            tasks = [make_task(priority=priority) for _ in range(repeats)]
            t0 = time.perf_counter()
            for task in tasks:
                fractal.receive_task(task)
            fractal._process_all_queues()
            elapsed = time.perf_counter() - t0

            completed = sum(1 for t in tasks if t.status == 'done')
            throughput = completed / elapsed if elapsed > 0 else 0

            results['modes'][mode_name] = {
                'sec': round(elapsed, 4),
                'completed': completed,
                'total': len(tasks),
                'throughput_tasks_per_sec': round(throughput, 2),
            }
        except Exception as e:
            results['modes'][mode_name] = {'error': str(e)}

    # 2. Циркуляция: k задач через _process_all_queues
    try:
        fractal = AdaptiveFractal(
            f"prof_circ_{uuid.uuid4().hex[:6]}",
            max_depth=2,
        )
        tasks = [make_task() for _ in range(repeats)]
        t0 = time.perf_counter()
        for task in tasks:
            fractal.receive_task(task)
        fractal._process_all_queues()
        elapsed = time.perf_counter() - t0
        completed = sum(1 for t in tasks if t.status == 'done')
        results['circulation'] = {
            'sec': round(elapsed, 4),
            'completed': completed,
            'total': len(tasks),
            'throughput_tasks_per_sec': round(completed / elapsed, 2) if elapsed > 0 else 0,
        }
    except Exception as e:
        results['circulation'] = {'error': str(e)}

    # 3. Вихрь: pass_through в трёх фазах (ground, excited, collapse)
    try:
        from core.tees_fractal_network import TEESVortex
        v = TEESVortex()
        phases = {}
        for phase_name, time_from, time_to in [
            ('ground', 1.0, 1.0),
            ('excited', 1.0, 5.0),
            ('collapse', 1.0, 100.0),
        ]:
            task = make_task(priority=10)
            t0 = time.perf_counter()
            v.pass_through(task, time_from=time_from, time_to=time_to)
            elapsed = time.perf_counter() - t0
            phases[phase_name] = {
                'sec': round(elapsed, 6),
                'state': v.state,
            }
        results['vortex'] = phases
    except Exception as e:
        results['vortex'] = {'error': str(e)}

    return results

# ─────────────────────────────────────────────────────────────
# Профилировщик
# ─────────────────────────────────────────────────────────────

def profile_node(beacon_id: str = 'default', force: bool = False,
                 quick: bool = True) -> Dict:
    """Профилирует узел. Если профиль есть, схема и железо совпали — грузит.
    Иначе — прогон тестов и атомарная запись."""
    path = Path.home() / f'.tees_hardware_{beacon_id}.json'

    if path.exists() and not force:
        try:
            profile = json.loads(path.read_text())
            cores, ram_gb = _get_cpu_info()
            gpu_info = _get_gpu_info()
            old_cores = profile.get('cpu', {}).get('cores')
            old_ram = profile.get('cpu', {}).get('ram_gb')
            old_gpu = (profile.get('gpu') or {}).get('name')
            new_gpu = gpu_info['name'] if gpu_info else None
            same_schema = profile.get('schema_version') == SCHEMA_VERSION
            if (same_schema and
                    old_cores == cores and
                    abs((old_ram or 0) - ram_gb) < 0.5 and
                    old_gpu == new_gpu):
                return profile
        except Exception:
            pass

    print(f"🧪 Профилировщик: {beacon_id} (quick={quick})")
    t0 = time.perf_counter()

    cores, ram_gb = _get_cpu_info()
    gpu_info = _get_gpu_info()

    profile = {
        'beacon_id': beacon_id,
        'timestamp': time.time(),
        'schema_version': SCHEMA_VERSION,
        'cpu': {'cores': cores, 'ram_gb': round(ram_gb, 1)},
        'gpu': gpu_info,
        'tests': {},
    }

    print("   CPU: Гровер (N=10M)...")
    profile['tests']['cpu_grover'] = _profile_cpu_grover(10_000_000)

    print("   CPU: змея (N=200K, медиана из 3)...")
    profile['tests']['cpu_zmeyka'] = _profile_cpu_zmeyka(200_000)

    # адаптивный блок GPU-тестов
    gpu_tests_ok = False
    if gpu_info:
        try:
            import cupy as cp
            _test_event = cp.cuda.Event()  # проверка, что Event() работает
            del _test_event
            gpu_tests_ok = True
        except Exception as e:
            print(f"   ⚠️ GPU-тесты пропущены: {e}")
            gpu_tests_ok = False

    if gpu_tests_ok:
        try:
            # ← ИЗМЕНЕНО v3.4: тяжёлый кернел (heavy=10_000), зоны 100K/500K/2M
            print("   GPU: поверхность параллелизма (зоны 100K/500K/2M, heavy=10K, repeats=5)...")
            profile['tests']['gpu_parallel_surface'] = _find_parallel_surface(
                zone_sizes=(100_000, 500_000, 2_000_000),
                k_list=(1, 2, 4),
                repeats=5,
                heavy=10_000)
            # одиночный свип на 100K оставлен для совместимости (limits)
            profile['tests']['gpu_parallelism'] = \
                profile['tests']['gpu_parallel_surface']['zones'].get('100000', {})
            print("   GPU: линейный поиск (N=10M, кэш, с прогревом)...")
            profile['tests']['gpu_linear'] = _profile_gpu_linear(10_000_000)
            print("   GPU: оценка max_n по VRAM...")
            profile['tests']['gpu_linear_boundary'] = _estimate_gpu_linear_max_n()
        except Exception as e:
            print(f"   ⚠️ GPU-тесты упали: {e}")
            profile['tests']['gpu_parallel_surface'] = None
            profile['tests']['gpu_parallelism'] = None
            profile['tests']['gpu_linear'] = None
            profile['tests']['gpu_linear_boundary'] = None
    else:
        print("   GPU: пропуск (cupy нет или Event() не работает)")
        profile['tests']['gpu_parallel_surface'] = None
        profile['tests']['gpu_parallelism'] = None
        profile['tests']['gpu_linear'] = None
        profile['tests']['gpu_linear_boundary'] = None

    print("   Fractal network: режимы reflex/learn/skill, циркуляция, вихрь...")
    profile['tests']['fractal_network'] = _profile_fractal_network(n=100_000)

    cpu_grover = profile['tests']['cpu_grover']
    cpu_zmeyka = profile['tests']['cpu_zmeyka']
    gpu_par = profile['tests']['gpu_parallelism'] or {}
    gpu_lin = profile['tests']['gpu_linear'] or {}
    gpu_bound = profile['tests']['gpu_linear_boundary'] or {}
    fractal = profile['tests']['fractal_network'] or {}

    zm_sec, zm_n = cpu_zmeyka.get('sec', 0), cpu_zmeyka.get('n', 0)
    zm_max = int(zm_n * 30.0 / zm_sec) if zm_sec > 0 else 0
    gl_sec = gpu_lin.get('sec', 0)
    cg_sec = cpu_grover.get('sec', 0)

    fractal_learn = fractal.get('modes', {}).get('learn', {})
    fractal_throughput = fractal_learn.get('throughput_tasks_per_sec', 0)

    # ← ИЗМЕНЕНО v3.3: limits по параллелизму берутся из лучшей зоны поверхности,
    # а не всегда из 100K. Это честнее: если на 500K k=2 подтверждён с порогом
    # 0.85, а на 100K k=4 прошёл на пороге 0.5 — в limits попадёт подтверждённое.
    surface = profile['tests']['gpu_parallel_surface'] or {}
    best_zone_key = surface.get('best_zone')
    best_zone = (surface.get('zones', {}) or {}).get(best_zone_key, gpu_par)

    profile['limits'] = {
        'cpu_grover_max_n': 10_000_000,
        'cpu_grover_sec': cg_sec,
        'cpu_zmeyka_max_n': zm_max,
        'cpu_zmeyka_sec_per_n': round(zm_sec / max(zm_n, 1), 12) if zm_sec else 0,
        'cpu_zmeyka_measured_note': 'экстраполяция из N=200K, бюджет 30 сек',
        'gpu_parallel_max_k': best_zone.get('max_k', 0) if best_zone else 0,
        'gpu_parallel_zone_size': best_zone.get('zone_size', 0) if best_zone else 0,
        'gpu_parallel_ratio': best_zone.get('ratio', 0) if best_zone else 0,
        'gpu_parallel_threshold': best_zone.get('threshold_at_best', 0) if best_zone else 0,
        'gpu_parallel_noise': best_zone.get('noise_at_best', 0) if best_zone else 0,
        'gpu_parallel_best_zone': best_zone_key,
        'gpu_overhead_sec': (surface.get('overhead', {}).get('k', {})
                             .get('1', {}).get('sec', 0)) if surface else 0,
        'gpu_parallel_measured': best_zone.get('measured', False) if best_zone else False,
        'gpu_linear_max_n': gpu_bound.get('max_n', 0),
        'gpu_linear_max_n_source': gpu_bound.get('source', 'none'),
        'gpu_linear_sec_at_10M': gl_sec,
        'gpu_linear_spread': gpu_lin.get('spread', 0),
        'gpu_linear_speedup_vs_cpu': (cg_sec / gl_sec) if gl_sec > 0 else 0.0,
        'fractal_network_measured': fractal.get('measured', False),
        'fractal_network_throughput_learn': fractal_throughput,
        'fractal_network_throughput_reflex': fractal.get('modes', {}).get('reflex', {}).get('throughput_tasks_per_sec', 0),
        'fractal_network_throughput_skill': fractal.get('modes', {}).get('skill', {}).get('throughput_tasks_per_sec', 0),
        'fractal_network_circulation_sec': fractal.get('circulation', {}).get('sec', 0),
        'fractal_network_vortex_phases': fractal.get('vortex', {}),
    }

    profile['profiling_sec'] = round(time.perf_counter() - t0, 2)

    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(profile, indent=2, ensure_ascii=False))
    try:
        tmp.replace(path)
        print(f"✅ Профиль записан: {path} (за {profile['profiling_sec']:.1f} сек)")
    except Exception as e:
        print(f"⚠️ Не удалось записать профиль: {e}")

    return profile

def load_profile(beacon_id: str = 'default') -> Optional[Dict]:
    path = Path.home() / f'.tees_hardware_{beacon_id}.json'
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except Exception:
        return None

# ─────────────────────────────────────────────────────────────
# choose_solver: fallback для простых случаев
# ─────────────────────────────────────────────────────────────

_MICRO_CACHE = {}

def _gpu_microtest_if_needed(profile: Optional[Dict]) -> Optional[Dict]:
    """Fallback: cupy есть, а профиля нет — один микротест ~40 мс."""
    try:
        import cupy as cp
    except ImportError:
        return profile
    if profile and profile.get('gpu'):
        return profile
    if 'micro' not in _MICRO_CACHE:
        t = _profile_gpu_linear(1_000_000, repeats=1)
        _MICRO_CACHE['micro'] = t
    if _MICRO_CACHE['micro'].get('sec', 0) > 0:
        if profile is None:
            profile = {'cpu': dict(zip(('cores', 'ram_gb'), _get_cpu_info())),
                       'gpu': _get_gpu_info(), 'limits': {}, 'tests': {}}
        profile['limits']['gpu_linear_max_n'] = _estimate_gpu_linear_max_n().get('max_n', 0)
        profile['limits']['gpu_linear_sec_at_1M'] = _MICRO_CACHE['micro'].get('sec', 0)
    return profile

def choose_solver(task_type: str, n: int, profile: Optional[Dict] = None) -> str:
    """Fallback для простых случаев. В поле работает фрактальный нетворк."""
    if task_type == 'grover':
        profile = _gpu_microtest_if_needed(profile)

    if profile is None:
        if task_type == 'tsp':
            if n < 10_000:
                return 'tsp_qubit'
            return 'zmeyka'
        return 'grover_cpu'

    limits = profile.get('limits', {})
    gpu = profile.get('gpu')

    if task_type == 'tsp':
        if n < 10_000:
            return 'tsp_qubit'
        if n <= limits.get('cpu_zmeyka_max_n', 2_000_000):
            return 'zmeyka'
        return 'zmeyka_processes'

    if task_type == 'grover':
        if gpu and n <= limits.get('gpu_linear_max_n', 0):
            return 'grover_gpu_cache'
        zone = limits.get('gpu_parallel_zone_size', 0)
        mk = limits.get('gpu_parallel_max_k', 0)
        if gpu and zone > 0 and mk > 0 and n <= zone * mk:
            return 'grover_gpu_zones'
        return 'grover_cpu'

    return 'unknown'

# ─────────────────────────────────────────────────────────────
# CLI для теста
# ─────────────────────────────────────────────────────────────

if __name__ == '__main__':
    import sys
    beacon_id = sys.argv[1] if len(sys.argv) > 1 else 'test'
    force = '--force' in sys.argv

    print(f"🧪 Профилировщик: {beacon_id}")
    profile = profile_node(beacon_id, force=force)

    print("\n📊 Профиль:")
    print(json.dumps(profile, indent=2, ensure_ascii=False))

    # ← ИЗМЕНЕНО v3.3: краткая читаемая сводка поверхности —
    # чтобы поверхность зон была видна глазами, а не только в JSON
    surface = (profile.get('tests', {}).get('gpu_parallel_surface') or {}).get('zones', {})
    if surface:
        print("\n🗺️ Поверхность параллелизма (зона → max_k [ratio @ threshold]):")
        _ov = (profile.get('tests', {}).get('gpu_parallel_surface') or {}).get('overhead', {})
        if _ov.get('measured'):
            _ok = _ov.get('k', {})
            print(f"   Пол измерения (overhead): " +
                ", ".join(f"k={k}: {v.get('sec', 0)*1e6:.1f} мкс" for k, v in _ok.items()))
        else:
            print("   Пол измерения: не замерен")
        for zs, r in sorted(surface.items(), key=lambda kv: int(kv[0])):
            if r.get('measured'):
                print(f"   {int(zs):>9,}: max_k={r['max_k']} "
                      f"[ratio={r['ratio']} @ thr={r.get('threshold_at_best', '-')}], "
                      f"noise={r.get('noise_at_best', '-')}")
            else:
                print(f"   {int(zs):>9,}: не замерилась")

    print("\n📊 choose_solver (fallback):")
    for task_type in ['tsp', 'grover']:
        for n in [100, 10_000, 1_000_000, 10_000_000, 100_000_000, 900_000_000]:
            solver = choose_solver(task_type, n, profile)
            print(f"   {task_type} n={n:,}: {solver}")
