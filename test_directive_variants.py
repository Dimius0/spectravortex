# test_directive_variants.py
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
    text = Path("JOURNAL.md").read_text(encoding="utf-8", errors="ignore")
    graph = build_field(text)
    print(f"Поле: {len(graph.modes)} мод")
    print("=" * 50)

    q = "вихрь"
    r = ask(q, graph)
    print(f"Вопрос: {q} | Ветвей: {len(r['branches'])}")

    # Директива 1: «ветвь 1»
    print("\n--- Директива: «ветвь 1» ---")
    d1 = parse_directive("ветвь 1")
    print(f"Парсинг: {d1}")
    r1 = follow_up(q, graph, r, d1)
    print(f"Блок (первые 250): {r1['block'][:250]}...")
    ans1 = llm_from_prompt(r1["prompt"])
    print(f"LLM: {ans1[:300]}")

    # Директива 2: «стоп»
    print("\n--- Директива: «стоп» ---")
    d2 = parse_directive("стоп")
    print(f"Парсинг: {d2}")
    r2 = follow_up(q, graph, r, d2)
    print(f"Блок тот же? {r2['block'] == r['block']}")
    print(f"Статус: {r2['status']}")

    # Директива 3: «глубже 7» без ветви
    print("\n--- Директива: «глубже 7» (без ветви) ---")
    d3 = parse_directive("глубже 7")
    print(f"Парсинг: {d3}")
    r3 = follow_up(q, graph, r, d3)
    print(f"Блок тот же? {r3['block'] == r['block']}")
    print(f"Статус: {r3['status']}")

if __name__ == "__main__":
    main()