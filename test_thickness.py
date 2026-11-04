# test_thickness.py
"""
Тест тонкости поля — рост 10 → 100 → 1000 мод.

Тонкость — способность резонанса различать моды.
Чем меньше tie (кандидатов с одинаковым резонансом) — тем тоньше.

Собираем поле из текста разной длины.
Задаём вопрос (мода из поля).
Смотрим:
- Сколько мод с максимальным резонансом (tie).
- Сколько мод с резонансом 0, 1, 2+.
"""

from voice.builder import build_field
from voice.graph import Graph
from voice.mode import Mode
from typing import List


# Базовый текст (короткий)
TEXT_SMALL = (
    "Кот мяукает громко. Пёс лает тихо. Птица поёт на ветке. "
    "Это первый абзац текста, достаточно длинный для проверки всех слоёв.\n\n"
    "Второй абзац текста для проверки. Он тоже достаточно длинный, "
    "чтобы пройти порог в пятьдесят символов и создать узел абзаца."
)

# Текст средний (повторяем с вариациями)
TEXT_MEDIUM = "\n\n".join([
    f"Кот мяукает громко. Пёс лает тихо. Птица поёт на ветке. Это абзац номер {i}, достаточно длинный для проверки всех слоёв."
    for i in range(10)
])

# Текст большой (ещё больше вариаций)
TEXT_LARGE = "\n\n".join([
    f"Кот мяукает громко. Пёс лает тихо. Птица поёт на ветке. Это абзац номер {i}, достаточно длинный для проверки всех слоёв. Дополнительный текст для увеличения поля."
    for i in range(100)
])


def analyze_thickness(graph: Graph, question: List[Mode], name: str):
    """
    Анализирует тонкость поля для заданного вопроса.

    Возвращает:
    - total: всего мод
    - tie: мод с максимальным резонансом
    - zero: мод с резонансом 0
    - one: мод с резонансом 1
    - two_plus: мод с резонансом 2+
    """
    scores = {}
    for h, m in graph.modes.items():
        scores[h] = graph.resonance(question, m)

    max_score = max(scores.values()) if scores else 0
    tie_count = sum(1 for s in scores.values() if s == max_score)
    zero_count = sum(1 for s in scores.values() if s == 0)
    one_count = sum(1 for s in scores.values() if s == 1)
    two_plus_count = sum(1 for s in scores.values() if s >= 2)

    total = len(graph)

    print(f"\n📊 {name}")
    print(f"   Всего мод: {total}")
    print(f"   Максимальный резонанс: {max_score}")
    print(f"   Tie (кандидатов с макс. резонансом): {tie_count}")
    print(f"   Резонанс 0: {zero_count} ({zero_count/total*100:.1f}%)")
    print(f"   Резонанс 1: {one_count} ({one_count/total*100:.1f}%)")
    print(f"   Резонанс 2+: {two_plus_count} ({two_plus_count/total*100:.1f}%)")
    print(f"   Tie/total: {tie_count/total*100:.1f}%")

    return {
        "total": total,
        "max_score": max_score,
        "tie": tie_count,
        "zero": zero_count,
        "one": one_count,
        "two_plus": two_plus_count,
    }


def main():
    print("=" * 60)
    print("ТЕСТ ТОНКОСТИ ПОЛЯ — РОСТ 10 → 100 → 1000 МОД")
    print("=" * 60)

    results = []

    # Малый текст
    graph_small = build_field(TEXT_SMALL)
    # Вопрос — слово «кот»
    kot = None
    for m in graph_small.modes.values():
        if m.content == "кот" and m.role == "noun":
            kot = m
            break
    assert kot is not None, "«кот» не найден в малом поле"

    r_small = analyze_thickness(graph_small, [kot], "МАЛОЕ ПОЛЕ (10-100 мод)")
    results.append(("small", r_small))

    # Средний текст
    graph_medium = build_field(TEXT_MEDIUM)
    kot = None
    for m in graph_medium.modes.values():
        if m.content == "кот" and m.role == "noun":
            kot = m
            break
    assert kot is not None, "«кот» не найден в среднем поле"

    r_medium = analyze_thickness(graph_medium, [kot], "СРЕДНЕЕ ПОЛЕ (100-1000 мод)")
    results.append(("medium", r_medium))

    # Большой текст
    graph_large = build_field(TEXT_LARGE)
    kot = None
    for m in graph_large.modes.values():
        if m.content == "кот" and m.role == "noun":
            kot = m
            break
    assert kot is not None, "«кот» не найден в большом поле"

    r_large = analyze_thickness(graph_large, [kot], "БОЛЬШОЕ ПОЛЕ (1000+ мод)")
    results.append(("large", r_large))

    # Итог
    print("\n" + "=" * 60)
    print("ИТОГ: ТОНКОСТЬ РАСТЁТ?")
    print("=" * 60)
    print(f"{'Поле':<10} {'Мод':<8} {'Tie':<8} {'Tie%':<8} {'Рез.0%':<8} {'Рез.2+%':<8}")
    print("-" * 60)
    for name, r in results:
        print(f"{name:<10} {r['total']:<8} {r['tie']:<8} {r['tie']/r['total']*100:<8.1f} {r['zero']/r['total']*100:<8.1f} {r['two_plus']/r['total']*100:<8.1f}")

    print("\n✅ Тест завершён")


if __name__ == "__main__":
    main()