# test_fractal_pattern.py
# 🧪 Тест интеграции метода Миланы в TEES фрактал

import sys
import os
import time
import numpy as np

# Добавляем core в путь (там лежит tees_fractal_network.py)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'core'))
sys.path.insert(0, '.')

from tees_fractal_network import AdaptiveFractal, Task
from tees_economy import TEESEconomy


def make_field_and_pattern(N=2000, ph=10, pw=10):
    """Поле N×N с двумя паттернами (рамка + крест)."""
    pattern = np.zeros((ph, pw), dtype=np.int32)
    pattern[0, :] = 1
    pattern[-1, :] = 1
    pattern[:, 0] = 1
    pattern[:, -1] = 1
    pattern[4:6, :] = 1
    pattern[:, 4:6] = 1

    field = np.zeros((N, N), dtype=np.int32)
    field[100:110, 200:210] = pattern
    field[1500:1510, 800:810] = pattern

    return field, pattern


def test_single_pattern_task():
    """Одна pattern-задача через фрактал."""
    print("\n" + "=" * 60)
    print("🧪 ТЕСТ 1: Одна pattern-задача через фрактал")
    print("=" * 60)

    field, pattern = make_field_and_pattern()

        # 🔥 Прогрев GPU (ритуал)
    print("\n  🔥 ПРОГРЕВ GPU:")
    print("     Ключ на старт!     ✅ (контекст cupy)")
    from tees_fractal_network import _find_pattern_vectorized
    _ = _find_pattern_vectorized(field, pattern)
    print("     Продувка!          ✅ (ядро cp.where)")
    print("     Протяжка!          ✅ (память выделена)")
    print("     Поехали! 🚀        ✅ (первый вызов выполнен)")
    print()

    fractal = AdaptiveFractal("V", max_depth=3)
    economy = TEESEconomy()
    fractal.economy = economy

    task = Task(
        id="pattern_1",
        type="pattern",
        priority=10,
        data={"field": field, "pattern": pattern},
    )
    fractal.receive_task(task)

    t0 = time.perf_counter()
    fractal._process_queue()
    t1 = time.perf_counter()

    result = task.data.get("_result", {})
    mode = task.data.get("_mode", "unknown")

    print(f"  ⏱️ Время: {(t1 - t0) * 1000:.2f} мс")
    print(f"  🧠 Режим: {mode}")
    print(f"  📍 Найдено: {result.get('count', '?')} совпадений")
    print(f"  📍 Координаты: {result.get('matches', [])}")
    print(f"  🔧 Метод: {result.get('method', '?')}")
    print(f"  🌪️ Вихрь: state={fractal.vortex.state}, "
          f"field_energy={fractal.vortex.field_energy:.2f}")
    print(f"  💎 Баланс: {economy.get_balance(fractal):.1f}")
    print(f"  👥 Агентов создано: {fractal.agent_pool.total_created}")
    print(f"  📊 Статистика: {fractal.get_stats()['metrics']}")

    return result


def test_many_pattern_tasks(n=10):
    """10 pattern-задач подряд — проверка утечек и пула."""
    print("\n" + "=" * 60)
    print(f"🧪 ТЕСТ 2: {n} pattern-задач подряд")
    print("=" * 60)

    field, pattern = make_field_and_pattern()

    # 🔥 Прогрев
    from tees_fractal_network import _find_pattern_vectorized
    _ = _find_pattern_vectorized(field, pattern)

    fractal = AdaptiveFractal("V2", max_depth=3)
    economy = TEESEconomy()
    fractal.economy = economy

    times = []
    for i in range(n):
        task = Task(
            id=f"pattern_{i}",
            type="pattern",
            priority=10,
            data={"field": field, "pattern": pattern},
        )
        fractal.receive_task(task)

        t0 = time.perf_counter()
        fractal._process_queue()
        t1 = time.perf_counter()
        times.append((t1 - t0) * 1000)

        result = task.data.get("_result", {})
        print(f"  [{i+1}/{n}] {times[-1]:.2f} мс, "
              f"найдено {result.get('count', '?')}, "
              f"агентов {fractal.agent_pool.total_created}")

    print(f"\n  📊 Среднее: {sum(times)/len(times):.2f} мс")
    print(f"  📊 Мин/Макс: {min(times):.2f} / {max(times):.2f} мс")
    print(f"  👥 Агентов создано: {fractal.agent_pool.total_created}")
    print(f"  📊 Статистика: {fractal.get_stats()['metrics']}")
    print(f"  💎 Баланс: {economy.get_balance(fractal):.1f}")
    print(f"  📊 Режимы: {fractal.get_stats().get('modes', {})}")

    return times


def test_direct_vs_fractal():
    """Сравнение: прямой вызов vs через фрактал."""
    print("\n" + "=" * 60)
    print("🧪 ТЕСТ 3: Прямой вызов vs через фрактал")
    print("=" * 60)

    from tees_fractal_network import _find_pattern_vectorized

    field, pattern = make_field_and_pattern()

    # Прямой вызов
    t0 = time.perf_counter()
    direct_matches = _find_pattern_vectorized(field, pattern)
    t1 = time.perf_counter()
    direct_time = (t1 - t0) * 1000

    # Через фрактал
    fractal = AdaptiveFractal("V3", max_depth=3)
    task = Task(
        id="pattern_direct",
        type="pattern",
        priority=10,
        data={"field": field, "pattern": pattern},
    )
    fractal.receive_task(task)

    t0 = time.perf_counter()
    fractal._process_queue()
    t1 = time.perf_counter()
    fractal_time = (t1 - t0) * 1000

    result = task.data.get("_result", {})

    print(f"  ⚡ Прямой вызов:  {direct_time:.2f} мс, найдено {len(direct_matches)}")
    print(f"  🌀 Через фрактал: {fractal_time:.2f} мс, найдено {result.get('count', '?')}")
    print(f"  📊 Накладные расходы: {fractal_time - direct_time:.2f} мс")
    print(f"  ✅ Совпадение результатов: "
          f"{set(map(tuple, direct_matches)) == set(map(tuple, result.get('matches', [])))}")


if __name__ == "__main__":
    print("🌀 ТЕСТ: Интеграция метода Миланы в TEES фрактал")

    test_single_pattern_task()
    test_many_pattern_tasks(n=10)
    test_direct_vs_fractal()

    print("\n" + "=" * 60)
    print("✅ Тесты завершены")
    print("=" * 60)