# test_fractal_focus.py
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'core'))

import random
import time
from core.tees_fractal_network import AdaptiveFractal, Task


def test_fractal_focus(n=10000, n_agents=4):
    """Интеграция: фрактал → агент → FocusCore."""
    random.seed(42)
    points = [(random.random() * 100, random.random() * 100) for _ in range(n)]
    
    # Создаём фрактал с пулом агентов
    fractal = AdaptiveFractal("test_focus", max_depth=2)
    
    # Задача focus
    task = Task(
        id="focus_test",
        type='focus',
        priority=10,
        data={
            'points': points,
            'k': 3,
        }
    )
    
    fractal.receive_task(task)
    
    t0 = time.perf_counter()
    fractal._process_queue()
    t_elapsed = time.perf_counter() - t0
    
    # Результат — в task.data['_result']
    result = task.data.get('_result', {})
    route = result.get('route', [])
    stats = result.get('stats', {})
    
    print(f"\n  N={n}, агентов={n_agents}:")
    print(f"    Задача: type={task.type}, status={task.status}")
    print(f"    Результат: route={len(route)} точек, method={result.get('method')}")
    print(f"    Stats: {stats}")
    print(f"    Время: {t_elapsed:.4f}s")
    print(f"    Агентов создано: {fractal.agent_pool.total_created}")
    
    # Проверки
    assert task.status == 'done', f"Задача не выполнена: {task.status}"
    assert len(route) == 3, f"Фокус должен быть 3, а не {len(route)}"
    assert result.get('method') == 'focus', f"Метод не focus: {result.get('method')}"
    assert stats.get('focused') == 3, f"focused != 3: {stats.get('focused')}"
    
    print(f"    ✅ Все проверки пройдены")
    return t_elapsed, len(route)

def test_beacon_focus():
    """Интеграция: Beacon → Astronomer → Fractal → Agent → FocusCore."""
    from network.tees_beacon_tees import Beacon

    b = Beacon('TEES_SCROLL_TEST', port=8333, test_mode=True)

    points = [(random.random() * 100, random.random() * 100) for _ in range(1000)]
    task = {'type': 'focus', 'points': points, 'k': 3}

    t0 = time.perf_counter()
    task_id = b.astronomer.receive_task(task, 'test')
    b.astronomer.process_tasks()
    t_elapsed = time.perf_counter() - t0

    # Результат — в results_cache
    result = b.astronomer.results_cache.get(task_id, {})
    route = result.get('route', [])
    stats = result.get('stats', {})

    print(f"\n  Beacon → FocusCore:")
    print(f"    task_id: {task_id[:8]}")
    print(f"    route: {len(route)} точек")
    print(f"    method: {result.get('method')}")
    print(f"    stats: {stats}")
    print(f"    Время: {t_elapsed:.4f}s")

    assert len(route) == 3, f"Фокус должен быть 3, а не {len(route)}"
    assert result.get('method') == 'focus', f"Метод не focus: {result.get('method')}"
    assert stats.get('focused') == 3, f"focused != 3: {stats.get('focused')}"

    print(f"    ✅ Все проверки пройдены")
    return t_elapsed, len(route)    


if __name__ == '__main__':
    print("=" * 60)
    print("🌀 Интеграция: фрактал → агент → FocusCore")
    print("=" * 60)
    
    # Малый N — проверка корректности
    test_fractal_focus(1000, n_agents=2)
    
    # Средний N — проверка скорости
    test_fractal_focus(100000, n_agents=4)
    
    # Большой N — проверка масштабирования
    test_fractal_focus(200000, n_agents=4)
    
    # Интеграция через Beacon
    print("\n" + "=" * 60)
    print("🌐 Интеграция: Beacon → Astronomer → Fractal → Agent → FocusCore")
    print("=" * 60)
    test_beacon_focus()
    
    print("\n✅ Готово.")