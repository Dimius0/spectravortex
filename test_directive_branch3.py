# test_directive_branch3.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from voice.builder import build_field
from voice.bridge import ask, parse_directive, follow_up
from voice.llm_bridge import ask_llm
import json, urllib.request

def llm_from_prompt(prompt):
    payload = json.dumps({
        "model": "local",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2,
    }).encode()
    req = urllib.request.Request(
        "http://127.0.0.1:8080/v1/chat/completions",
        data=payload,
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as resp:
        data = json.load(resp)
    return data["choices"][0]["message"]["content"].strip()

def main():
    text = Path("JOURNAL_2.md").read_text(encoding="utf-8", errors="ignore")
    graph = build_field(text)
    print(f"Поле: {len(graph.modes)} мод")
    print("=" * 50)

    q = "вихрь"
    r = ask(q, graph)
    print(f"Вопрос: {q} | Ветвей: {len(r['branches'])}")

    # Первый ответ LLM (перечисление ветвей)
    r1 = ask_llm(q, graph)
    print(f"\nПервый ответ LLM: {r1['answer'][:300]}")

    # Директива: «ветвь 3, глубже 4»
    print("\n--- Директива: «ветвь 3, глубже 4» ---")
    d = parse_directive("ветвь 3, глубже 4")
    print(f"Парсинг: {d}")
    r2 = follow_up(q, graph, r, d)
    print(f"Статус: {r2['status']}")
    print(f"Блок (первые 300): {r2['block'][:300]}...")

    # Второй ответ LLM
    ans2 = llm_from_prompt(r2["prompt"])
    print(f"\nВторой ответ LLM: {ans2[:400]}")

if __name__ == "__main__":
    main()