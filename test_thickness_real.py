# test_thickness_real.py
"""
Тест тонкости поля на реальном тексте.

Читает файл, строит поле, анализирует тонкость.
Можно сравнить разные тексты (разные файлы).

Использование:
    python test_thickness_real.py путь/к/файлу.txt
    python test_thickness_real.py файл1.txt файл2.txt файл3.txt
"""

import sys
from pathlib import Path
from typing import List, Dict

from voice.builder import build_field
from voice.graph import Graph
from voice.mode import Mode


def analyze_thickness(graph: Graph, question: List[Mode], name: str) -> Dict:
    """
    Анализирует тонкость поля для заданного вопроса.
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
        "name": name,
        "total": total,
        "max_score": max_score,
        "tie": tie_count,
        "zero": zero_count,
        "one": one_count,
        "two_plus": two_plus_count,
    }


def process_file(filepath: str, question_content: str = "кот") -> Dict:
    """
    Читает файл, строит поле, анализирует тонкость.
    """
    path = Path(filepath)
    if not path.exists():
        print(f"❌ Файл не найден: {filepath}")
        return None

    text = path.read_text(encoding="utf-8", errors="ignore")
    print(f"\n📖 Файл: {filepath}")
    print(f"   Символов: {len(text)}")

    graph = build_field(text)
    print(f"   Мод в поле: {len(graph)}")

    # Найдём вопрос — моду с content == question_content
    question = None
    for m in graph.modes.values():
        if m.content == question_content:
            question = m
            break

    if question is None:
        print(f"   ⚠️ Вопрос «{question_content}» не найден в поле")
        return {
            "name": filepath,
            "total": len(graph),
            "max_score": 0,
            "tie": 0,
            "zero": len(graph),
            "one": 0,
            "two_plus": 0,
        }

    print(f"   Вопрос: «{question.content}» (role={question.role})")
    return analyze_thickness(graph, [question], filepath)


def main():
    print("=" * 60)
    print("ТЕСТ ТОНКОСТИ ПОЛЯ НА РЕАЛЬНОМ ТЕКСТЕ")
    print("=" * 60)

    if len(sys.argv) < 2:
        print("\n⚠️ Использование:")
        print("   python test_thickness_real.py путь/к/файлу.txt [--question слово]")
        print("   python test_thickness_real.py файл1.txt файл2.txt [--question слово]")
        return

    # Парсинг --question
    question_content = "кот"  # по умолчанию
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

    # Итог
    if results:
        print("\n" + "=" * 60)
        print("ИТОГ: ТОНКОСТЬ НА РАЗНЫХ ТЕКСТАХ")
        print("=" * 60)
        print(f"{'Файл':<30} {'Мод':<8} {'Tie':<8} {'Tie%':<8} {'Рез.0%':<8} {'Рез.2+%':<8}")
        print("-" * 70)
        for r in results:
            total = r["total"]
            if total == 0:
                continue
            print(f"{r['name'][:28]:<30} {total:<8} {r['tie']:<8} {r['tie']/total*100:<8.1f} {r['zero']/total*100:<8.1f} {r['two_plus']/total*100:<8.1f}")

    print("\n✅ Тест завершён")


if __name__ == "__main__":
    main()