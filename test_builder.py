# test_builder.py
"""
Тест voice/builder.py — сборка поля из текста.

Проверяем:
1. Все 7 слоёв созданы.
2. Связи между слоями — через parents.
3. Детерминизм: те же входы → те же хеши.
4. «кот» ≠ «ток».
5. Перетекание: буква → слог → слово → фраза → предложение.

Тексты — длиннее 50 символов на абзац (порог _split_paragraphs).
"""

from voice.builder import build_field
from voice.graph import Graph
from voice.mode import Mode


def test_all_layers_created():
    """Все 7 слоёв созданы."""
    text = (
        "Кот мяукает громко. Пёс лает тихо. Птица поёт на ветке. "
        "Это первый абзац текста, достаточно длинный для проверки всех слоёв.\n\n"
        "Второй абзац текста для проверки. Он тоже достаточно длинный, "
        "чтобы пройти порог в пятьдесят символов и создать узел абзаца."
    )
    graph = build_field(text)

    roles = {m.role for m in graph.modes.values()}
    print(f"\n📊 Граф: {len(graph)} мод")
    print(f"   Роли: {sorted(roles)}")

    assert "letter" in roles, "Нет слоя букв"
    assert "syllable" in roles, "Нет слоя слогов"
    assert "noun" in roles or "verb" in roles, "Нет слоя слов"
    assert "phrase" in roles, "Нет слоя фраз"
    assert "sentence" in roles, "Нет слоя предложений"
    assert "paragraph" in roles, "Нет слоя абзацев"
    assert "text" in roles, "Нет слоя текста"

    print("✅ Все 7 слоёв созданы")


def test_parents_links():
    """Связи между слоями — через parents."""
    text = "Кот мяукает громко. Пёс лает тихо. Птица поёт на ветке. Это длинный текст для проверки связей между слоями."
    graph = build_field(text)

    kot = None
    for m in graph.modes.values():
        if m.content == "кот" and m.role == "noun":
            kot = m
            break

    assert kot is not None, "Слово «кот» не найдено"
    assert len(kot.parents) > 0, "У «кот» нет parents (связей со слогами)"

    for parent_hash in kot.parents:
        parent = graph.get(parent_hash)
        assert parent is not None, f"Parent {parent_hash} не найден в графе"
        assert parent.role == "syllable", f"Parent {parent_hash} — не слог, а {parent.role}"

    print(f"✅ «кот» → parents: {len(kot.parents)} слогов")


def test_determinism():
    """Детерминизм: те же входы → те же хеши."""
    text = "Кот мяукает громко. Пёс лает тихо. Птица поёт на ветке. Это длинный текст для проверки детерминизма."

    graph1 = build_field(text)
    graph2 = build_field(text)

    assert len(graph1) == len(graph2), f"Разное число мод: {len(graph1)} vs {len(graph2)}"

    for h in graph1.modes:
        assert h in graph2.modes, f"Хеш {h} отсутствует во втором графе"

    print(f"✅ Детерминизм: {len(graph1)} мод — те же хеши")


def test_kot_ne_tok():
    """«кот» ≠ «ток» (content в hash)."""
    text = "Кот и ток — разные слова. Это длинный текст для проверки различия хешей."
    graph = build_field(text)

    kot = None
    tok = None
    for m in graph.modes.values():
        if m.content == "кот" and m.role == "noun":
            kot = m
        if m.content == "ток" and m.role == "noun":
            tok = m

    assert kot is not None, "Слово «кот» не найдено"
    assert tok is not None, "Слово «ток» не найдено"
    assert kot.hash != tok.hash, f"«кот» и «ток» — один хеш: {kot.hash}"

    print(f"✅ «кот» ({kot.hash[:8]}...) ≠ «ток» ({tok.hash[:8]}...)")


def test_symmetric_resonance():
    """Симметрия: «кот» → «ко» = 1 (backward), «ко» → «кот» = 1 (forward)."""
    text = "Кот мяукает громко. Пёс лает тихо. Это длинный текст для проверки симметрии резонанса."
    graph = build_field(text)

    kot = None
    ko = None
    for m in graph.modes.values():
        if m.content == "кот" and m.role == "noun":
            kot = m
        if m.content == "ко" and m.role == "syllable":
            ko = m

    assert kot is not None, "Слово «кот» не найдено"
    assert ko is not None, "Слог «ко» не найден"

    forward = graph.resonance([ko], kot)
    backward = graph.resonance([kot], ko)

    assert forward == 1, f"Forward «ко»→«кот» = {forward}, ожидалось 1"
    assert backward == 1, f"Backward «кот»→«ко» = {backward}, ожидалось 1"

    print(f"✅ Симметрия: forward={forward}, backward={backward}")


if __name__ == "__main__":
    print("=" * 60)
    print("ТЕСТ voice/builder.py — СБОРКА ПОЛЯ ИЗ ТЕКСТА")
    print("=" * 60)

    test_all_layers_created()
    test_parents_links()
    test_determinism()
    test_kot_ne_tok()
    test_symmetric_resonance()

    print("\n" + "=" * 60)
    print("✅ ВСЕ ТЕСТЫ ПРОЙДЕНЫ")
    print("=" * 60)