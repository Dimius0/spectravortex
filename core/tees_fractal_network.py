# tees_fractal_network.py
# 🌀 Адаптивная фрактальная сеть TEES

import time
import math
import threading
from typing import List, Dict, Optional, Any
from dataclasses import dataclass, field
try:
    from .tees_economy import TEESEconomy
    from .tees_skill_index import SkillIndex
except ImportError:
    from tees_economy import TEESEconomy
    from tees_skill_index import SkillIndex


# ═══════════════════════════════════════
# РЕСУРСНЫЕ ЛИМИТЫ (защита от свопа!)
# ═══════════════════════════════════════

import os

# ═══════════════════════════════════════
# АДАПТИВНЫЕ ПОРОГИ (от доступной RAM)
# ═══════════════════════════════════════

def _get_adaptive_thresholds():
    """Пороги — от свободной RAM. Адаптивно в моменте."""
    try:
        import psutil
        total_ram = psutil.virtual_memory().total / (1024 * 1024)
        free_ram = psutil.virtual_memory().available / (1024 * 1024)
    except:
        total_ram = 4096
        free_ram = 1000
    
    min_reserve = max(30, int(free_ram * 0.05))
    max_swap = max(500, int(total_ram * 0.3))
    return min_reserve, max_swap

MIN_RESERVE, MAX_SWAP_USED = _get_adaptive_thresholds()


MAX_RAM_USAGE = 0.8        # Верхний предел: 80% RAM
MIN_FREE_RAM = 300         # Нижний резерв: 300 MB для ОС

def _get_adaptive_max_agents(base: int = 3, minimum: int = 3, maximum: int = 1000):
    """
    🧠 v2.9: Адаптив max_agents — от RAM и ядер.
    
    Не «10 захардкожено». А — от железа.
    """
    try:
        import psutil
        free_ram_mb = psutil.virtual_memory().available / (1024 * 1024)
    except:
        free_ram_mb = 1000
    
    cores = os.cpu_count() or 1
    
    # ~1 MB на агента (грубо)
    by_ram = int(free_ram_mb * 0.3)  # 30% RAM
    by_cores = cores * 50            # 50 агентов на ядро
    
    max_agents = min(by_ram, by_cores, maximum)
    max_agents = max(max_agents, minimum)
    
    return max_agents

@dataclass
class Task:
    """📦 Задача для фрактала."""
    id: str
    type: str = 'generic'
    priority: int = 1
    data: Any = None
    created_at: float = field(default_factory=time.time)
    status: str = 'pending'
    transfer_depth: int = 0

def _find_pattern_vectorized(field, pattern, backend=None):
    """
    Метод Миланы (десантирование + плацдарм).
    field: np.ndarray или cp.ndarray
    pattern: np.ndarray или cp.ndarray
    """
    import numpy as np

    if backend is None:
        try:
            import cupy as cp
            XP = cp
        except ImportError:
            XP = np
    else:
        XP = backend

    # 🔧 Конверсия в XP-массив (если backend — cupy, а field — numpy)
    if XP is not np:
        if not isinstance(field, XP.ndarray):
            field = XP.asarray(field)
        if not isinstance(pattern, XP.ndarray):
            pattern = XP.asarray(pattern)
    else:
        if not isinstance(field, np.ndarray):
            field = np.asarray(field)
        if not isinstance(pattern, np.ndarray):
            pattern = np.asarray(pattern)

    h, w = field.shape
    ph, pw = pattern.shape

    # 1. Характерная точка (центр)
    cy, cx = ph // 2, pw // 2
    val = pattern[cy, cx]
    if val == 0:
        for y in range(ph):
            for x in range(pw):
                if pattern[y, x] != 0:
                    cy, cx = y, x
                    val = pattern[y, x]
                    break
            if val != 0:
                break

    # 2. Десантирование
    ys, xs = XP.where(field == val)
    if len(ys) == 0:
        return []

    # 3. Кандидаты
    y0s = ys - cy
    x0s = xs - cx
    valid = (y0s >= 0) & (x0s >= 0) & (y0s + ph <= h) & (x0s + pw <= w)
    y0s = y0s[valid]
    x0s = x0s[valid]
    if len(y0s) == 0:
        return []

    # 4. Векторная проверка
    dy = XP.arange(ph)
    dx = XP.arange(pw)
    yy = y0s[:, None, None] + dy[None, :, None]
    xx = x0s[:, None, None] + dx[None, None, :]
    windows = field[yy, xx]

    matches = XP.all(windows == pattern, axis=(-2, -1))
    idx = XP.where(matches)[0]
    idx = idx.get() if hasattr(idx, 'get') else idx

    # 🔧 int() от cupy-скаляра — через .item() для чистоты
    result = []
    for i in idx:
        y0 = y0s[i]
        x0 = x0s[i]
        y0 = int(y0.item()) if hasattr(y0, 'item') else int(y0)
        x0 = int(x0.item()) if hasattr(x0, 'item') else int(x0)
        result.append((y0, x0))
    return result    


class Agent:
    """⚛️ Простой агент — рабочая единица фрактала."""
    def __init__(self, agent_id: str, cluster=None):
        self.id = agent_id
        self.busy = False
        self.tasks_done = 0
        self.coherence = 1.0
        self.cluster = cluster  # 🌐 v2.9: мост к кластеру

        # 🎯 FocusCore — своё ядро с фокусом-3 (лениво)
        self._focus_core = None
    
    def solve(self, task: Task):
        """Решение задачи — через кластер, если он есть."""
        self.busy = True
        task.status = 'solving'
        
        try:
            # 🎯 focus и pattern — не требуют кластера, самодостаточны
            task_data = task.data if isinstance(task.data, dict) else {}
            task_type = task.type or task_data.get('type', 'generic')
            
            if task_type == 'focus':
                points = task_data.get('points', [])   
                k = task_data.get('k', 3)
         
                if self._focus_core is None:
                    from core.focus_core import FocusCore
                    self._focus_core = FocusCore(
                        core_id=hash(self.id) % 10000,
                        focus_size=k,
                    )
                else:
                    self._focus_core.reset()
                
                for i, (x, y) in enumerate(points):
                    self._focus_core.add(x, y, i)
                
                removals = task_data.get('removals', [])
                for pid in removals:
                    self._focus_core.remove(pid)
                
                task_data['_result'] = {
                    'route': self._focus_core.order(),
                    'method': 'focus',
                    'stats': self._focus_core.stats(),
                    'solver': task_data.get('_solver', 'unknown'),
                }
                task.data = task_data
            
            elif task_type == 'pattern':
                # 🧪 Метод Миланы: десантирование + плацдарм (самодостаточен)
                field = task_data.get('field')
                pattern_data = task_data.get('pattern')  # переименуем, чтобы не путать с task_type

                if field is not None and pattern_data is not None:
                    try:
                        matches = _find_pattern_vectorized(field, pattern_data)
                        task_data['_result'] = {
                            'matches': matches,
                            'count': len(matches),
                            'method': 'milana_pattern',
                            'solver': 'pattern_vision',
                        }
                    except Exception as e:
                        task_data['_result'] = {'error': str(e)}
                else:
                    task_data['_result'] = {'error': 'no_field_or_pattern'}
                task.data = task_data
            
            elif self.cluster is not None:
                if task_type == 'tsp':
                    cities = task_data.get('cities', [])
                    if cities:
                        solver = task_data.get('_solver', 'tsp_qubit')
                        if solver == 'zmeyka':
                            result = self.cluster.solve_tsp_gradient(cities)
                        elif solver == 'efc':
                            result = self.cluster.solve_tsp_parallel(cities, n_partitions=10)
                        else:
                            result = self.cluster.solve_tsp(cities)
                        task_data['_result'] = {
                            'distance': result.get('distance', 0.0),
                            'route': result.get('route', []),
                            'solver': solver,
                        }
                    else:
                        task_data['_result'] = {'error': 'no_cities'}
                
                elif task_type == 'grover':
                    n_items = task_data.get('n_items', 100000)
                    target = task_data.get('target', n_items - 1)
                    solver = task_data.get('_solver', 'grover_cpu')

                    # 🧪 v3.4: GPU-кэш (cupy). Если n > gpu_linear_max_n —
                    # разбиваем на зоны по ZONE_SIZE (ранний выход).
                    # Fallback — CPU (cluster.grover_search_parallel).
                    USE_INT64 = target > 2_147_483_647
                    if USE_INT64:
                        ZONE_SIZE = 100_000_000  # 100M int64 = 800 MB
                    else:
                        ZONE_SIZE = 200_000_000  # 200M int32 = 800 MB
                    result = None
                    if solver == 'grover_gpu_cache':
                        try:
                            import cupy as cp
                            if n_items <= ZONE_SIZE:
                                # Одна зона — как раньше
                                data_gpu = cp.arange(n_items, dtype=(cp.int64 if USE_INT64 else cp.int32))
                                found_arr = cp.where(data_gpu == target)[0]
                                if len(found_arr):
                                    result = {
                                        'found': True,
                                        'index': int(found_arr[0].item()),
                                        'partitions': 1,
                                        'candidates': 1,
                                    }
                                else:
                                    result = {
                                        'found': False,
                                        'index': -1,
                                        'partitions': 1,
                                        'candidates': 0,
                                    }
                                del data_gpu, found_arr
                            else:
                                # Много зон — последовательно, ранний выход
                                found_index = None
                                n_zones = (n_items + ZONE_SIZE - 1) // ZONE_SIZE
                                for z in range(n_zones):
                                    zone_start = z * ZONE_SIZE
                                    zone_end = min(zone_start + ZONE_SIZE, n_items)
                                    zone_size = zone_end - zone_start
                                    if target < zone_start or target >= zone_end:
                                        # Цель не в этой зоне — пропускаем
                                        continue
                                    data_gpu = cp.arange(zone_start, zone_end, dtype=(cp.int64 if USE_INT64 else cp.int32))
                                    found_arr = cp.where(data_gpu == target)[0]
                                    if len(found_arr):
                                        found_index = zone_start + int(found_arr[0].item())
                                        del data_gpu, found_arr
                                        break
                                    del data_gpu, found_arr
                                if found_index is not None:
                                    result = {
                                        'found': True,
                                        'index': found_index,
                                        'partitions': n_zones,
                                        'candidates': 1,
                                    }
                                else:
                                    result = {
                                        'found': False,
                                        'index': -1,
                                        'partitions': n_zones,
                                        'candidates': 0,
                                    }
                            cp.get_default_memory_pool().free_all_blocks()
                        except Exception as e:
                            print(f"  ⚠️ GPU grover failed ({e}), fallback to CPU")
                            result = None

                    if result is None:
                        # CPU fallback — только если n <= safety_limit (иначе MemoryError)
                        try:
                            import psutil
                            free_gb = psutil.virtual_memory().available / (1024 ** 3)
                        except Exception:
                            free_gb = 1.0
                        # ~28 байт на Python int в list(range(n)) + запас
                        safety_n = int(free_gb * 1024**3 * 0.5 / 28)
                        if n_items > safety_n:
                            result = {
                                'found': False,
                                'index': -1,
                                'partitions': 0,
                                'candidates': 0,
                                'error': 'hardware_limit',
                                'n': n_items,
                                'safety_n': safety_n,
                                'message': f'Требуется GPU (n={n_items} > safety_n={safety_n})',
                            }
                        else:
                            data = list(range(n_items))
                            result = self.cluster.grover_search_parallel(data, target)
                            del data

                    task_data['_result'] = {
                        **result,
                        'solver': solver,
                    }
                
                elif task_type == 'sha256':
                    import hashlib
                    src = task_data.get('data', 'TEES task')
                    task_data['_result'] = {
                        'hash': hashlib.sha256(src.encode()).hexdigest(),
                        'solver': task_data.get('_solver', 'unknown'),
                    }
                
                else:
                    time.sleep(0.01 * task.priority)
                    task_data['_result'] = {
                        'status': 'stub',
                        'solver': task_data.get('_solver', 'unknown'),
                    }
                
                task.data = task_data
            
            else:
                time.sleep(0.01 * task.priority)
        except Exception as e:
            import traceback
            print(f"  ❌ Agent.solve error: {e}")
            traceback.print_exc()
            if isinstance(task.data, dict):
                task.data['_result'] = {'error': str(e)}
        finally:
            task.status = 'done'
            self.tasks_done += 1
            self.busy = False


class AgentPool:
    def __init__(self, base_size: int = 3, max_agents: int = 100, cluster=None):
        self.available: List[Agent] = []
        self.busy: List[Agent] = []
        self.base_size = base_size
        self.max_agents = max_agents
        self.total_created = 0
        self._lock = threading.Lock()
        self.cluster = cluster  # 🌐 v2.9: мост к кластеру
        
        for i in range(base_size):
            self._create_agent()
    
    def _create_agent(self):
        agent = Agent(f"agent_{self.total_created}", cluster=self.cluster)
        self.total_created += 1
        self.available.append(agent)
        return agent
    
    def acquire(self) -> Optional[Agent]:
        with self._lock:
            if self.available:
                agent = self.available.pop()
                self.busy.append(agent)
                return agent
            
            if self.total_created < self.max_agents:
                agent = self._create_agent()
                self.busy.append(agent)
                return agent
            
            return None
    
    def release(self, agent: Agent):
        with self._lock:
            if agent in self.busy:
                self.busy.remove(agent)
                self.available.append(agent)
    
    def get_available_count(self) -> int:
        with self._lock:
            return len(self.available)
    
    def shrink_to_base(self):
        with self._lock:
            while len(self.available) > self.base_size:
                self.available.pop()

class TEESVortex:
    """
    🌪️ TEES-вихрь с эмерджентными порогами.
    Константы выводятся из опыта, а не задаются жёстко!
    """
    def __init__(self):
        self.size = 1.0
        self.time_gradient = 1.0
        self.state = 'ground'
        self.phase = 0.0
        self.time_ratios_history = []
        self.state_energy = {'ground': 0.0, 'excited': 0.0, 'collapse': 0.0, 'emission': 0.0}
    
        # Ёмкости (адаптивные границы)
        self.priority_max = 10
        self.ratio_max = 2.0
        self.energy_rate = 0.1

        # Пределы сжатия/расширения
        self.size_min = 0.1      # упругая твёрдость
        self.size_max = 10.0     # топологическая замкнутость
        
        # Бигармонические условия
        self.psi = 1.0
        self.dpsi_dn = 0.0
        self.d2psi_dn2 = 0.0
        self.d3psi_dn3 = 0.0
        self.field_energy = 0.0
    
    def pass_through(self, task: Task, time_from: float, time_to: float,
                    bypass_excited: bool = False):
        """Задача проходит через вихрь. Пороги — эмерджентные!
        
        bypass_excited=True — рефлекс/навык: пропускаем excited,
        сразу collapse.
        """
        ratio = time_to / time_from if time_from > 0 else 1.0
        
        self.time_ratios_history.append(ratio)
        if len(self.time_ratios_history) > 100:
            self.time_ratios_history.pop(0)
        
        # 🧠 v2.9: рефлекс/навык — без excited
        if bypass_excited:
            if abs(ratio - 1.0) <= 1.0:
                self._enter_ground(task)
            else:
                self._enter_collapse(task, ratio)
            return task
        
        compression_threshold = self._derive_compression_threshold()
        expansion_threshold = self._derive_expansion_threshold()
        
        if abs(ratio - 1.0) <= compression_threshold:
            self._enter_ground(task)
        elif abs(ratio - 1.0) <= expansion_threshold:
            self._enter_excited(task, ratio)
        else:
            self._enter_collapse(task, ratio)
        
        return task
    
    def _derive_compression_threshold(self):
        """Порог сжатия из статистики флуктуаций."""
        if len(self.time_ratios_history) < 3:
            return 0.2  # Начальная оценка
        
        ratios = self.time_ratios_history[-10:]
        mean = sum(ratios) / len(ratios)
        std = (sum((r - mean)**2 for r in ratios) / len(ratios)) ** 0.5
        
        return max(0.01, std)
    
    def _derive_expansion_threshold(self):
        """Порог раздутия из максимального наблюдаемого."""
        if len(self.time_ratios_history) < 5:
            return 10.0  # Начальная оценка
        
        return max(self.time_ratios_history[-20:]) * 2
    
    def _enter_ground(self, task: Task):
        """Основное состояние — равновесие."""
        if self.state != 'ground':
            print(f"  🌀 Вихрь в равновесии (ground)")
        self.state = 'ground'
        self.size = 1.0
        self.time_gradient = 1.0
        # Приоритет не меняется
    
    def _enter_excited(self, task: Task, ratio: float):
        """∂ψ/∂n — нормальная производная (граничное условие 2)."""
        if self.state != 'excited':
            print(f"  🌪️ Вихрь распух (возбуждён, градиент {ratio:.2f})")
        self.state = 'excited'
        self.size = math.sqrt(abs(ratio))
        self.time_gradient = ratio
        
        # Адаптивно: priority_max — от ёмкости
        priority_max = getattr(self, 'priority_max', 10)
        ratio_max = getattr(self, 'ratio_max', 2.0)
        task.priority = min(
            priority_max,
            int(task.priority * min(ratio, ratio_max))
        )
        
        self.psi = 1.0
        self.dpsi_dn = ratio
        self.d2psi_dn2 = 0.0
        self.d3psi_dn3 = 0.0
    
    def _enter_collapse(self, task: Task, ratio: float = 1.0):
        """∂²ψ/∂n² — вторая производная (граничное условие 3).
        + emission — ∂³ψ/∂n³ (граничное условие 4).
        + отскок — упругое расширение."""
        if self.state != 'collapse':
            print(f"  ⚛️ СХЛОПЫВАНИЕ! Излучение в поле!")
        self.state = 'collapse'
        self.size = 1.0 / ratio
        self.time_gradient = 0.0
        
        self.psi = 1.0
        self.dpsi_dn = 0.0
        self.d2psi_dn2 = ratio
        self.d3psi_dn3 = 0.0
        
        # Ёмкость: переполнение (проверяем ПЕРВЫМ — главное условие)
        if ratio > self.ratio_max:
            self._enter_emission(task)
            return
        
        # Ёмкость: предел сжатия (упругая твёрдость)
        if self.size < self.size_min:
            self.size = self.size_min
            self._enter_rebound(task)
            return
        
        # Обычное схлопывание → ground
        self._enter_ground(task)

    def _enter_rebound(self, task: Task):
        """Отскок — упругое расширение после сжатия."""
        if self.state != 'отскок':
            print(f"  🔄 ОТСКОК! Упругое расширение.")
        self.state = 'отскок'
        
        # Упругое расширение
        self.size = self.size * 1.5
        
        # Топологическая замкнутость (предел расширения)
        if self.size > self.size_max:
            self.size = self.size_max
            self._enter_emission(task)
            return
        
        self._enter_ground(task)

    def _enter_emission(self, task: Task):
        """Излучение — выход. Акт проявления решения."""
        if self.state != 'emission':
            print(f"  💥 ИЗЛУЧЕНИЕ! Решение проявлено.")
        self.state = 'emission'
        self.size = 0.0
        self.time_gradient = 0.0
        
        emitted = task.priority
        task.data = {'original_priority': emitted}
        task.priority = 0
        
        if not hasattr(self, 'field_energy'):
            self.field_energy = 0.0
        
        energy_rate = getattr(self, 'energy_rate', 0.1)
        self.field_energy += emitted * energy_rate
        
        self.psi = 1.0
        self.dpsi_dn = 0.0
        self.d2psi_dn2 = 0.0
        self.d3psi_dn3 = emitted
        
        # Возврат в ground
        self._enter_ground(task)        
    
    def get_stats(self):
        return {
            'size': self.size,
            'state': self.state,
            'time_gradient': self.time_gradient,
            'history_size': len(self.time_ratios_history),
            'field_energy': getattr(self, 'field_energy', 0.0),
            'psi': getattr(self, 'psi', 0.0),
            'dpsi_dn': getattr(self, 'dpsi_dn', 0.0),
            'd2psi_dn2': getattr(self, 'd2psi_dn2', 0.0),
            'd3psi_dn3': getattr(self, 'd3psi_dn3', 0.0),
            'size_min': self.size_min,
            'size_max': self.size_max,
        }

class AdaptiveFractal:
    """
    🌀 Адаптивный фрактал с пулом агентов.
    """
    MAX_TRANSFER_DEPTH = 3
    SHRINK_IDLE_TIME = 30
    SHRINK_LOAD_THRESHOLD = 0.2
    
    def __init__(self, fractal_id: str, depth: int = 0, max_depth: int = 5, cluster=None):
        self.cluster = cluster  # 🌐 v2.9: мост к кластеру
        self.id = fractal_id
        self.depth = depth
        self.max_depth = max_depth
        # Время масштабируется фрактально: D = 2.5 (турбулентность!)
        self.time_scale = depth ** (1/2.5) if depth > 0 else 1.0
        self.vortex = TEESVortex()  # TEES-вихрь для переходов!
        max_agents = _get_adaptive_max_agents()
        self.agent_pool = AgentPool(base_size=3, max_agents=max_agents, cluster=cluster)
        self._thread_semaphore = threading.Semaphore(os.cpu_count() * 2)
        self.economy = None  # Подключается родителем!
        self.resource_balance = 0.0  # Ресурс фрактала
        self.sub_fractals: List['AdaptiveFractal'] = []
        self.neighbors: List['AdaptiveFractal'] = []
        self.task_queue: List[Task] = []
        self.load = 0.0
        self.created_at = time.time()
        self.last_activity = time.time()

        # 🧠 v2.9: файл индексов — сформированный навык
        self.skill_index = SkillIndex(path=f"~/.tees_skill_index_{fractal_id}.json")
        # 🌐 v2.9: сохранить навык при завершении процесса
        import atexit
        atexit.register(self.skill_index.save)
        
        self.metrics = {
            'tasks_received': 0,
            'tasks_completed': 0,
            'tasks_transferred': 0,
            'growth_events': 0,
            'shrink_events': 0
        }
    
    def receive_task(self, task: Task):
        if task.transfer_depth > self.MAX_TRANSFER_DEPTH:
            print(f"  ⚠️ Задача {task.id} достигла максимальной глубины передачи")
            return
        
        self.task_queue.append(task)
        self.metrics['tasks_received'] += 1
        self.last_activity = time.time()
        # НЕ запускаем обработку сразу — копим задачи!
    
    def _process_queue(self):
        """Обработка очереди с ПАРАЛЛЕЛЬНЫМИ агентами!
        
        🧠 v2.9: три режима — рефлекс, обучение, навык.
        """
        active_threads = []
        
        while self.task_queue:
            agent = self.agent_pool.acquire()
            
            if agent:
                task = self.task_queue.pop(0)
                
                # 🧠 v2.9: выбор режима — только если не выбран
                task.data = task.data or {}
                if isinstance(task.data, dict) and '_mode' not in task.data:
                    mode = self._choose_mode(task)
                    task.data['_mode'] = mode['mode']
                    task.data['_action'] = mode['action']
                
                self._thread_semaphore.acquire()
                thread = threading.Thread(
                    target=self._solve_in_thread_wrapper,
                    args=(agent, task),
                    daemon=True
                )
                thread.start()
                active_threads.append(thread)
            else:
                if self.depth < self.max_depth:
                    self._grow_deeper()
                elif self.neighbors:
                    self._request_neighbors()
                else:
                    break
        
        # Ждём завершения всех потоков!
        for thread in active_threads:
            thread.join()
        
        # 🌀 v2.9: обработать субагентов
        for sub in self.sub_fractals:
            if sub.task_queue:
                sub._process_queue()

    def _collect_all_tasks(self) -> List[Task]:
        """🌀 v2.9: собрать все задачи со всех фракталов."""
        tasks = list(self.task_queue)
        for sub in self.sub_fractals:
            tasks.extend(sub._collect_all_tasks())
        return tasks

    def _count_all_tasks(self) -> int:
        """🌀 v2.9: сколько задач во всех фракталах."""
        count = len(self.task_queue)
        for sub in self.sub_fractals:
            count += sub._count_all_tasks()
        return count

    def _process_all_queues(self, max_rounds: int = 100):
        """
        🌀 v2.9: циркуляция задач по всем фракталам.
        
        Не «спуск вниз». А — цикл.
        Задачи возвращаются наверх, когда агенты освобождаются.
        """
        round_num = 0
        
        while round_num < max_rounds:
            round_num += 1
            
            # 1. Сколько задач всего?
            total = self._count_all_tasks()
            if total == 0:
                break
            
            # 2. Обрабатываем корень
            self._process_queue()
            
            # 3. Обрабатываем sub_fractals
            for sub in self.sub_fractals:
                if sub.task_queue:
                    sub._process_queue()
                    
                    # 🌀 v2.9: вернуть оставшиеся задачи в root, если есть свободные агенты
                    if sub.task_queue and self.agent_pool.get_available_count() > 0:
                        with self.agent_pool._lock:
                            while sub.task_queue and self.agent_pool.available:
                                self.task_queue.append(sub.task_queue.pop(0))
                                self.metrics['tasks_received'] += 1
            
            # 4. Проверка: остались ли задачи?
            remaining = self._count_all_tasks()
            if remaining == 0:
                break
            
            # 5. Если не уменьшилось — выходим (защита)
            if remaining >= total:
                break
        
        print(f"  🌀 Циркуляция: {round_num} раундов, обработано {round_num} раз")            
    
    def _solve_in_thread(self, agent, task):
        mode = 'unknown'
        if isinstance(task.data, dict):
            mode = task.data.get('_mode', 'unknown')

        # 🌪️ Вихрь — перед решением (tees на каждой задаче)
        task = self.vortex.pass_through(task, self.time_scale, self.time_scale)

        agent.solve(task)
        # Спам убран: только итог (astronomer логирует результат).
        self.agent_pool.release(agent)
        self.metrics['tasks_completed'] += 1
        
        # Считаем по режимам
        if not hasattr(self, '_mode_counts'):
            self._mode_counts = {'reflex': 0, 'learn': 0, 'skill': 0}
        self._mode_counts[mode] = self._mode_counts.get(mode, 0) + 1
        
        # 💎 Зарабатываем ресурс!
        if self.economy:
            self.economy.accrue(self, 'solve_task')
            self.resource_balance = self.economy.get_balance(self)
        self.load = self._calc_load()

    def _solve_in_thread_wrapper(self, agent, task):
        """Обёртка: гарантирует release семафора в finally."""
        try:
            self._solve_in_thread(agent, task)
        finally:
            self._thread_semaphore.release()    
    
    def _calc_load(self) -> float:
        total = self.agent_pool.total_created
        available = self.agent_pool.get_available_count()
        busy = max(0, total - available - len(self.agent_pool.busy))
        
        if total == 0:
            return 0.0
        
        return min(1.0, max(0.0, busy / total))
    
    def _choose_mode(self, task: Task) -> Dict[str, Any]:
        """
        🧠 v2.9: Три режима — рефлекс, обучение, навык.
        
        Порядок:
        1. Рефлекс — срочно (priority >= 100).
        2. Навык — если есть индекс.
        3. Обучение — иначе.
        """
        # Размер задачи — из data, не из priority
        n_items = 0
        if isinstance(task.data, dict):
            n_items = task.data.get('n_items',
                                    task.data.get('n_cities', 0))
        
        task_dict = {'type': task.type, 'n_items': n_items}
        
        # 1. Рефлекс — срочно
        if task.priority >= 100:
            return {
                'mode': 'reflex',
                'action': {
                    'cell_size_factor': 2.0,
                    'threads': 1,
                    'bypass_excited': True,
                },
            }
        
        # 2. Навык — если есть индекс
        skill = self.skill_index.get(task_dict)
        if skill:
            return {
                'mode': 'skill',
                'action': skill['action'],
            }
        
        # 3. Обучение — иначе
        return {
            'mode': 'learn',
            'action': {
                'cell_size_factor': 1.0,
                'threads': min(4, os.cpu_count() or 1),
                'bypass_excited': False,
            },
        }
    
    def can_grow(self):
        """🛡️ Проверка: можно ли расти?"""
        try:
            import psutil
            total_ram = psutil.virtual_memory().total / (1024 * 1024)
            used_ram = psutil.virtual_memory().used / (1024 * 1024)
            swap_used = psutil.swap_memory().used / (1024 * 1024)
        except:
            return True, "OK"
        
        if swap_used > MAX_SWAP_USED:
            return False, f"Своп {swap_used:.0f} MB > {MAX_SWAP_USED} MB"
        
        max_allowed = total_ram * MAX_RAM_USAGE
        if used_ram >= max_allowed:
            return False, f"Предел {MAX_RAM_USAGE*100:.0f}%: {used_ram:.0f}/{max_allowed:.0f} MB"
        
        reserve = max_allowed - used_ram
        if reserve < MIN_RESERVE:
            return False, f"Мало запаса: {reserve:.0f} MB < {MIN_RESERVE} MB"
        
        return True, "OK"
    
    def _grow_deeper(self):
        """Рост вглубь ТОЛЬКО если безопасно!"""
        can, reason = self.can_grow()
        if not can:
            print(f"  ⛔ Нет роста: {reason}")
            return
        
        new_sub = AdaptiveFractal(
            f"{self.id}_sub{len(self.sub_fractals)}",
            depth=self.depth + 1,
            max_depth=self.max_depth,
            cluster=self.cluster
        )
        self.sub_fractals.append(new_sub)
        self.metrics['growth_events'] += 1
        
        for agent in new_sub.agent_pool.available[:]:
            new_sub.agent_pool.available.remove(agent)
            self.agent_pool.available.append(agent)
        
        print(f"  🌀 Рост вглубь: {new_sub.id} (глубина {new_sub.depth}, агентов: {self.agent_pool.total_created})")

        # 🌪️ Передаём задачи в субагента через TEES-вихрь!
        if self.task_queue:
            task = self.task_queue.pop(0)
            
            # 🧠 v2.9: фиксируем режим родителем
            task.data = task.data or {}
            if isinstance(task.data, dict) and '_mode' not in task.data:
                mode = self._choose_mode(task)
                task.data['_mode'] = mode['mode']
                task.data['_action'] = mode['action']
            
            task = self.vortex.pass_through(
                task,
                time_from=self.time_scale,
                time_to=new_sub.time_scale
            )
            print(f"  🌪️ Задача {task.id} ушла вглубь через вихрь ({self.vortex.state})")
            new_sub.receive_task(task)
    
    def _shrink_if_idle(self):
        idle_time = time.time() - self.last_activity
        
        if self.load < self.SHRINK_LOAD_THRESHOLD and idle_time > self.SHRINK_IDLE_TIME:
            for sub in self.sub_fractals:
                sub._shrink_if_idle()
            
            self.sub_fractals = [
                s for s in self.sub_fractals 
                if s.agent_pool.get_available_count() > 0 or s.task_queue
            ]
            
            self.agent_pool.shrink_to_base()
            self.metrics['shrink_events'] += 1
            print(f"  🔄 Сжатие: {self.id} вернулся к базовой форме")
            self.last_activity = time.time()
    
    def connect(self, other: 'AdaptiveFractal'):
        if other not in self.neighbors:
            self.neighbors.append(other)
        if self not in other.neighbors:
            other.neighbors.append(self)
    
    def _request_neighbors(self):
        """🌀 v2.10: передача через симбионтов (фрактал фракталов)."""
        if not self.task_queue:
            return

        # 1. Прямые соседи — если свободны
        for neighbor in self.neighbors:
            if neighbor.load < 0.7:
                task = self.task_queue.pop(0)
                task.transfer_depth += 1
                task = self.vortex.pass_through(
                    task, time_from=self.time_scale, time_to=neighbor.time_scale
                )
                self.metrics['tasks_transferred'] += 1
                print(f"  🤝 Передача симбионту {neighbor.id}: {task.id}")
                neighbor.receive_task(task)
                return

        # 2. Соседи соседей — даже если прямой сосед занят
        for neighbor in self.neighbors:
            for sub_neighbor in neighbor.neighbors:
                if sub_neighbor is self:
                    continue
                if sub_neighbor.load < 0.5:
                    task = self.task_queue.pop(0)
                    task.transfer_depth += 1
                    if task.transfer_depth > self.MAX_TRANSFER_DEPTH:
                        self.task_queue.insert(0, task)
                        return
                    task = self.vortex.pass_through(
                        task, time_from=self.time_scale, time_to=sub_neighbor.time_scale
                    )
                    self.metrics['tasks_transferred'] += 1
                    print(f"  🌐 Передача через {neighbor.id} → {sub_neighbor.id}: {task.id}")
                    sub_neighbor.receive_task(task)
                    return
    
    def get_all_agents_count(self) -> int:
        total = self.agent_pool.total_created
        for sub in self.sub_fractals:
            total += sub.get_all_agents_count()
        return total
    
    def get_stats(self):
        """🌀 v2.9: агрегируем modes из sub_fractals."""
        modes = dict(getattr(self, '_mode_counts', {}))
        for sub in self.sub_fractals:
            sub_modes = getattr(sub, '_mode_counts', {})
            for k, v in sub_modes.items():
                modes[k] = modes.get(k, 0) + v
        
        return {
            'id': self.id,
            'depth': self.depth,
            'agents': self.agent_pool.total_created,
            'total_agents': self.get_all_agents_count(),
            'load': self.load,
            'queue': len(self.task_queue),
            'sub_fractals': len(self.sub_fractals),
            'neighbors': len(self.neighbors),
            'metrics': self.metrics,
            'modes': modes,
        }
    
    def __del__(self):
        for neighbor in self.neighbors:
            if self in neighbor.neighbors:
                neighbor.neighbors.remove(self)
        self.sub_fractals.clear()
        self.agent_pool.available.clear()
        self.agent_pool.busy.clear()


if __name__ == "__main__":
    print("🌀 TEES v2.2 — Глубина + Передача + Вихри!")
    print("=" * 50)
    
    # Глубже!
    fractal_a = AdaptiveFractal("A", max_depth=7)
    fractal_b = AdaptiveFractal("B", max_depth=7)
    fractal_c = AdaptiveFractal("C", max_depth=7)
    # 💎 Подключаем общую экономику!
    economy = TEESEconomy()
    fractal_a.economy = economy
    fractal_b.economy = economy
    fractal_c.economy = economy
    
    # Все связаны!
    fractal_a.connect(fractal_b)
    fractal_b.connect(fractal_c)
    fractal_c.connect(fractal_a)
    
    print(f"\n📊 Старт:")
    print(f"  A: глубина 0, время {fractal_a.time_scale:.2f}, агентов: {fractal_a.agent_pool.total_created}")
    
    # ═══════════════════════════════
    # ТЕСТ 1: ГЛУБИНА — растим вглубь!
    # ═══════════════════════════════
    print(f"\n📦 Раздаём задачи ВСЕМ фракталам!")
    # A получает 500
    for i in range(500):
        task = Task(id=f"task_A_{i}", priority=10)
        fractal_a.receive_task(task)
    
    # B получает 500
    for i in range(500):
        task = Task(id=f"task_B_{i}", priority=10)
        fractal_b.receive_task(task)
    
    # C получает 500
    for i in range(500):
        task = Task(id=f"task_C_{i}", priority=10)
        fractal_c.receive_task(task)
    
    start_time = time.time()
    fractal_a._process_queue()
    fractal_b._process_queue()
    fractal_c._process_queue()
    elapsed = time.time() - start_time
    print(f"  ⏱️ Время: {elapsed:.2f} сек")
    print(f"  A: {fractal_a.get_stats()}")
    print(f"  Вихрь A: {fractal_a.vortex.get_stats()}")
    
    # ═══════════════════════════════
    # ТЕСТ 2: ПЕРЕДАЧА — между фракталами!
    # ═══════════════════════════════
    print(f"\n🧪 ТЕСТ 2: Передача — 2000 задач, A переполнен!")
    # Имитируем, что A на глубине 3 (время быстрее!)
    fractal_a.time_scale = 3 ** (1/2.5)  # ~1.55
    fractal_b.time_scale = 1.0
    
    for i in range(2000):
        task = Task(id=f"transfer_{i}", priority=50)
        fractal_a.receive_task(task)
    
    start_time = time.time()
    fractal_a._process_queue()
    fractal_b._process_queue()
    fractal_c._process_queue()
    elapsed = time.time() - start_time
    print(f"  ⏱️ Время: {elapsed:.2f} сек")
    print(f"  A: {fractal_a.get_stats()}")
    print(f"  B: {fractal_b.get_stats()}")
    print(f"  C: {fractal_c.get_stats()}")
    print(f"  Вихрь A: {fractal_a.vortex.get_stats()}")
    
    # ═══════════════════════════════
    # ТЕСТ 3: СИНГЛЕТ — принудительный прогон!
    # ═══════════════════════════════
    print(f"\n🧪 ТЕСТ 3: Схлопывание — принудительный прогон через вихрь!")
    
    # Сбрасываем историю вихря для чистого теста
    fractal_a.vortex.time_ratios_history = []
    
    # Принудительно прогоняем задачу с ОГРОМНОЙ разницей времени!
    collapse_task = Task(id="collapse_test", priority=100)
    
    print(f"  До: priority={collapse_task.priority}")
    
    result = fractal_a.vortex.pass_through(
        collapse_task,
        time_from=1.0,
        time_to=100.0
    )
    
    print(f"  После: priority={result.priority}")
    print(f"  Данные: {result.data}")
    print(f"  Вихрь: {fractal_a.vortex.get_stats()}")
    
    # ═══════════════════════════════
    # ПРОВЕРКА ПОЛНОГО ЦИКЛА ВИХРЯ
    # ═══════════════════════════════
    print(f"\n🧪 ПОЛНЫЙ ЦИКЛ ВИХРЯ:")

    print(f"\n🧪 ПРОВЕРКА ЗАМКНУТОСТИ:")
    task_test = Task(id="closure_test", priority=10)

    # Цикл 5 раз
    for i in range(5):
        v = fractal_a.vortex
        v.pass_through(task_test, time_from=1.0, time_to=100.0)
        print(f"  Цикл {i+1}: state={v.state}, field_energy={v.field_energy:.2f}")
    
    # 1. Сжатый (разница мала)
    task1 = Task(id="cycle_1", priority=10)
    fractal_a.vortex.pass_through(task1, time_from=1.0, time_to=1.1)
    print(f"  Compressed: {fractal_a.vortex.state}")
    
    # 2. Раздутый (разница умеренная)
    task2 = Task(id="cycle_2", priority=10)
    fractal_a.vortex.pass_through(task2, time_from=1.0, time_to=5.0)
    print(f"  Expanded: {fractal_a.vortex.state}")
    
    # 3. Синглет (разница огромная)
    task3 = Task(id="cycle_3", priority=10)
    fractal_a.vortex.pass_through(task3, time_from=1.0, time_to=100.0)
    print(f"  Collapse (схлопывание): {fractal_a.vortex.state}")
    
    print(f"\n📊 ФИНАЛ:")
    print(f"  Вихрь A: {fractal_a.vortex.get_stats()}")
    print(f"\n💎 ЭКОНОМИКА:")
    print(f"  Баланс A: {economy.get_balance(fractal_a):.1f}")
    print(f"  Баланс B: {economy.get_balance(fractal_b):.1f}")
    print(f"  Баланс C: {economy.get_balance(fractal_c):.1f}")
    print(f"  Общая энергия: {economy.total_energy:.1f}")
    print(f"  Жирок: {economy.fat_reserves:.1f}")
    economy.verify_balance()