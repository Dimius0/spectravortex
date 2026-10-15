# test_three_modes_full.py
# 🧠 Полный тест: три режима в реальном цикле

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'core'))

from tees_fractal_network import AdaptiveFractal, Task


def run():
    print("=" * 60)
    print("🧠 Полный тест: три режима в цикле")
    print("=" * 60)
    
    fractal = AdaptiveFractal("MODES_TEST3", max_depth=3)
    
    # Предзаполняем индекс ТОЛЬКО для tiny (n_items=0)
    fractal.skill_index.put(
        {'type': 'generic', 'n_items': 0},
        {'cell_size_factor': 1.5, 'threads': 2}
    )
    
    # 1. Рефлекс — priority >= 100
    for i in range(10):
        task = Task(id=f"reflex_{i}", priority=100)
        task.data = {'n_items': 0}
        fractal.receive_task(task)
    
    # 2. Навык — priority < 100, n_items=0 (bucket tiny, в индексе)
    for i in range(10):
        task = Task(id=f"skill_{i}", priority=10)
        task.data = {'n_items': 0}
        fractal.receive_task(task)
    
    # 3. Обучение — priority < 100, n_items=50000 (bucket small, не в индексе)
    for i in range(10):
        task = Task(id=f"learn_{i}", priority=10)
        task.data = {'n_items': 50000}
        fractal.receive_task(task)
    
    fractal._process_all_queues()
    
    print(f"\n📊 Режимы:")
    print(f"   {fractal._mode_counts}")
    
    print(f"\n📊 Stats:")
    print(f"   {fractal.get_stats()['modes']}")
    
    print(f"\n📊 SkillIndex:")
    print(f"   {fractal.skill_index.get_stats()}")


if __name__ == "__main__":
    run()