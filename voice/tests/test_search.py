# test_search.py
"""
Тест voice/search.py — поиск на готовом поле.

Поле строится ОДИН раз. Потом — серия вопросов.
Метрика: время сборки vs время поиска.
"""

import time
from pathlib import Path

from voice.builder import build_field
from voice.search import search


def main():
    print("=" * 60)
    print("ТЕСТ ПОИСКА НА ГОТОВОМ ПОЛЕ")
    print("=" * 60)

    path = Path("JOURNAL.md")
    if not path.exists():
        print("⚠️ JOURNAL.md не найден")
        return

    text = path.read_text(encoding="utf-8", errors="ignore")
    print(f"\n📖 JOURNAL.md: {len(text)} символов")

    # 1. Сборка поля (ОДИН раз)
    t0 = time.time()
    graph = build_field(text)
    build_time = time.time() - t0
    print(f"⏱️ Сборка поля: {build_time:.2f} сек ({len(graph)} мод)")

    # 2. Серия вопросов (без сборки)
    questions = ["поле", "TEES", "мод", "фрактал", "вихрь"]
    print(f"\n🔍 Серия вопросов ({len(questions)}):")

    total_search = 0.0
    for q in questions:
        t0 = time.time()
        answer, exact = search(q, graph)
        elapsed = time.time() - t0
        total_search += elapsed
        if answer is None:
            print(f"   «{q}»: уточните вопрос ({elapsed*1000:.2f} мс)")
        else:
            print(f"   «{q}»: {len(answer)} мод, exact={exact} ({elapsed*1000:.2f} мс)")
            for m in answer:
                print(f"      - {m.role}: {m.content[:60]}")

    print(f"\n✅ Сборка: {build_time:.2f} сек")
    print(f"✅ Поиск: {total_search*1000:.2f} мс на {len(questions)} вопросов "
          f"({total_search/len(questions)*1000:.2f} мс/вопрос)")


if __name__ == "__main__":
    main()