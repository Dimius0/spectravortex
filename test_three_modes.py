# test_three_modes.py
# 🧠 Тест: три режима (рефлекс, обучение, навык)

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'core'))

from tees_fractal_network import AdaptiveFractal, Task


def run():
    print("=" * 60)
    print("🧠 Три режима: рефлекс, обучение, навык")
    print("=" * 60)
    
    fractal = AdaptiveFractal("TEST", max_depth=3)
    
    # 1. Рефлекс (priority=100)
    task_reflex = Task(id="reflex", priority=100)
    mode = fractal._choose_mode(task_reflex)
    print(f"\n⚡ Рефлекс:   {mode['mode']}")
    print(f"   action:   {mode['action']}")
    
    # 2. Обучение (priority=10)
    task_learn = Task(id="learn", priority=10)
    mode = fractal._choose_mode(task_learn)
    print(f"\n📚 Обучение: {mode['mode']}")
    print(f"   action:   {mode['action']}")
    
    # 3. Навык (после обучения)
    fractal.skill_index.put(
        {'type': 'generic', 'n_items': 10},
        {'cell_size_factor': 1.5, 'threads': 2}
    )
    task_skill = Task(id="skill", priority=10)
    mode = fractal._choose_mode(task_skill)
    print(f"\n🧠 Навык:    {mode['mode']}")
    print(f"   action:   {mode['action']}")
    
    # 4. Stats
    print(f"\n📊 Статистика SkillIndex:")
    print(f"   {fractal.skill_index.get_stats()}")
    
    print("\n" + "=" * 60)
    print("✅ Тест завершён")
    print("=" * 60)


if __name__ == "__main__":
    run()