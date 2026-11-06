# test_logic.py
from voice.builder import build_field
from voice.logic import infer_for, validate, furkate

TEXT = "Кот мяукает громко. Пёс лает тихо. Это длинный текст для проверки всех слоёв."
graph = build_field(TEXT)

inf, exact = infer_for("кот", graph)
print(f"infer: {inf.role}:{inf.content} exact={exact}, parents={len(inf.parents)}")

ok, v_exact = validate(graph, inf, [graph.get(h) for h in inf.parents])
print(f"validate: follows={ok}, exact={v_exact}")

landing = next(m for m in graph.modes.values() if m.content == "кот" and m.role == "noun")
related = furkate(graph, landing)
print(f"furkate: {len(related)} мод, roles={[m.role for m in related]}")

# ----------------------------------------------------------------------
# reason — цикл: infer → validate → furkate
# ----------------------------------------------------------------------

from voice.logic import reason

result = reason("кот", graph)
print(f"\nreason: honest={result['honest']}")
print(f"  inference: {result['inference'].role if result['inference'] else None}")
print(f"  exact: {result['exact']}")
print(f"  premises: {len(result['premises'])}")
print(f"  validated: {result['validated']} (exact={result['validate_exact']})")
print(f"  furkated: {len(result['furkated'])} мод")
for m in result['furkated']:
    print(f"    - {m.role}: {m.content[:40]}")

# ----------------------------------------------------------------------
# validate_linguistic — проверка TEES-обмена (voice/linguistic.py)
# ----------------------------------------------------------------------

from voice.logic import validate_linguistic

print("\nvalidate_linguistic (TEES-обмен):")
pairs = [
    ("кот", "кота"),
    ("кот", "коту"),
    ("кот", "пса"),
    ("модели", "модель"),
    ("трава", "травы"),
    ("условия", "условие"),
]
for a, b in pairs:
    result = validate_linguistic(a, b)
    print(f"  {a} ↔ {b}: {result}")    