# test_llm_bridge_directive.py
"""Тест: bridge.ask() → LLM → директива → follow_up → LLM."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from voice.builder import build_field
from voice.bridge import ask, parse_directive, follow_up
from voice.llm_bridge import ask_llm

def main():
    text = Path("JOURNAL.md").read_text(encoding="utf-8", errors="ignore")
    graph = build_field(text)
    print(f"Поле: {len(graph.modes)} мод")
    print("=" * 50)

    q = "вихрь"
    r = ask(q, graph)
    print(f"Вопрос: {q}")
    print(f"Ветвей: {len(r['branches'])}")
    print(f"Промпт (первые 300): {r['prompt'][:300]}...")
    print("-" * 50)

    # Первый ответ LLM
    r1 = ask_llm(q, graph)
    print(f"Первый ответ LLM: {r1['answer'][:300]}")
    print("-" * 50)

    # Директива модели (имитируем: «ветвь 2, глубже 5»)
    directive = parse_directive("ветвь 2, глубже 5")
    print(f"Директива: {directive}")
    r2 = follow_up(q, graph, r, directive)
    print(f"Углублённый блок (первые 300): {r2['block'][:300]}...")
    print("-" * 50)

    # Второй ответ LLM (по углублённому блоку)
    # Используем ask_llm с параметрами? Нет — просто отправляем r2['prompt'] в LLM
    import json, urllib.request
    payload = json.dumps({
        "model": "local",
        "messages": [{"role": "user", "content": r2["prompt"]}],
        "temperature": 0.2,
    }).encode()
    req = urllib.request.Request(
        "http://127.0.0.1:8080/v1/chat/completions",
        data=payload,
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as resp:
        data = json.load(resp)
    answer2 = data["choices"][0]["message"]["content"].strip()
    print(f"Второй ответ LLM: {answer2[:400]}")

if __name__ == "__main__":
    main()