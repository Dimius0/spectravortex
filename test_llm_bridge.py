# test_llm_bridge.py
"""Тест: bridge.ask() → промпт → LLM → ответ."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from voice.builder import build_field
from voice.llm_bridge import ask_llm

def main():
    text = Path("JOURNAL_2.md").read_text(encoding="utf-8", errors="ignore")
    graph = build_field(text)
    print(f"Поле: {len(graph.modes)} мод")
    print("=" * 50)

    for q in ["что такое поле", "вихрь", "TEES"]:
        r = ask_llm(q, graph)
        print(f"Вопрос: {q}")
        print(f"Статус: {r['status']} | Ветвей: {r['branches']}")
        if r["answer"]:
            print(f"Ответ: {r['answer'][:300]}")
        else:
            print("Ответ: —")
        print("-" * 50)

if __name__ == "__main__":
    main()