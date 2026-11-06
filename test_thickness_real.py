# test_thickness_real.py
"""
Тест поиска на реальном тексте.

Читает файл, строит поле, ищет через search.
Метрики: время сборки, время поиска.
Резонанс не используется.

Использование:
    python test_thickness_real.py путь/к/файлу.txt [--question слово]
    python test_thickness_real.py файл1.txt файл2.txt [--question слово]
"""

import sys
import time
from pathlib import Path
from typing import Dict

from voice.builder import build_field
from voice.search import search


def process_file(filepath: str, question_content: str = "поле") -> Dict:
    path = Path(filepath)
    if not path.exists():
        print(f"❌ Файл не найден: {filepath}")
        return None

    text = path.read_text(encoding="utf-8", errors="ignore")
    print(f"\n📖 Файл: {filepath}")
    print(f"   Символов: {len(text)}")

    # Сборка поля
    t0 = time.time()
    graph = build_field(text)
    build_time = time.time() - t0
    print(f"   Сборка: {build_time:.2f} сек ({len(graph)} мод)")

    # Поиск
    t0 = time.time()
    answer, exact = search(question_content, graph)
    search_time = time.time() - t0

    if answer is None:
        print(f"   🔍 «{question_content}»: уточните вопрос ({search_time*1000:.2f} мс)")
        return {
            "name": filepath,
            "mods": len(graph),
            "build_time": build_time,
            "search_time": search_time,
            "answer_len": 0,
            "exact": False,
        }

    print(f"   🔍 «{question_content}»: {len(answer)} мод, exact={exact} ({search_time*1000:.2f} мс)")
    for m in answer:
        print(f"      - {m.role}: {m.content[:60]}")

    return {
        "name": filepath,
        "mods": len(graph),
        "build_time": build_time,
        "search_time": search_time,
        "answer_len": len(answer),
        "exact": exact,
    }


def main():
    print("=" * 60)
    print("ТЕСТ ПОИСКА НА РЕАЛЬНОМ ТЕКСТЕ (без резонанса)")
    print("=" * 60)

    if len(sys.argv) < 2:
        print("\n⚠️ Использование:")
        print("   python test_thickness_real.py путь/к/файлу.txt [--question слово]")
        print("   python test_thickness_real.py файл1.txt файл2.txt [--question слово]")
        return

    question_content = "поле"
    files = []
    i = 1
    while i < len(sys.argv):
        if sys.argv[i] == "--question" and i + 1 < len(sys.argv):
            question_content = sys.argv[i + 1]
            i += 2
        else:
            files.append(sys.argv[i])
            i += 1

    print(f"\n🔍 Вопрос: «{question_content}»")

    results = []
    for filepath in files:
        r = process_file(filepath, question_content)
        if r is not None:
            results.append(r)

    if results:
        print("\n" + "=" * 60)
        print("ИТОГ: СБОРКА + ПОИСК")
        print("=" * 60)
        print(f"{'Файл':<28} {'Мод':<8} {'Сборка':<10} {'Поиск':<10} {'Ответ':<8} {'exact':<6}")
        print("-" * 70)
        for r in results:
            print(f"{r['name'][:26]:<28} {r['mods']:<8} "
                  f"{r['build_time']:<10.2f} {r['search_time']*1000:<10.2f} "
                  f"{r['answer_len']:<8} {str(r['exact']):<6}")

    print("\n✅ Тест завершён")


if __name__ == "__main__":
    main()