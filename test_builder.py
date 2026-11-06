# test_builder.py
"""
Тест voice/builder.py — сборка поля из текста.

Проверяем:
1. Все 7 слоёв созданы.
2. Связи между слоями — через parents.
3. Детерминизм: те же входы → те же хеши.
4. «кот» ≠ «ток».
5. Симметрия: forward=1, backward=1.
6. Время сборки.
"""

import time
from pathlib import Path

from voice.builder import build_field
from voice.graph import Graph
from voice.mode import Mode


TEXT_TEST = (
    "Кот мяукает громко. Пёс лает тихо. Птица поёт на ветке. "
    "Это первый абзац текста, достаточно длинный для проверки всех слоёв.\n\n"
    "Второй абзац текста для проверки. Он тоже достаточно длинный, "
    "чтобы пройти порог в пятьдесят символов и создать узел абзаца."
)


def test_all_layers_created():
    graph = build_field(TEXT_TEST)
    roles = {m.role for m in graph.modes.values()}
    print(f"\n📊 Граф: {len(graph)} мод")
    print(f"   Роли: {sorted(roles)}")
    assert "letter" in roles
    assert "syllable" in roles
    assert "noun" in roles or "verb" in roles
    assert "phrase" in roles
    assert "sentence" in roles
    assert "paragraph" in roles
    assert "text" in roles
    print("✅ Все 7 слоёв созданы")


def test_parents_links():
    graph = build_field(TEXT_TEST)
    kot = next((m for m in graph.modes.values()
                if m.content == "кот" and m.role == "noun"), None)
    assert kot is not None
    assert len(kot.parents) > 0
    for ph in kot.parents:
        p = graph.get(ph)
        assert p is not None and p.role == "syllable"
    print(f"✅ «кот» → parents: {len(kot.parents)} слогов")


def test_determinism():
    g1 = build_field(TEXT_TEST)
    g2 = build_field(TEXT_TEST)
    assert len(g1) == len(g2)
    for h in g1.modes:
        assert h in g2.modes
    print(f"✅ Детерминизм: {len(g1)} мод — те же хеши")


def test_kot_ne_tok():
    graph = build_field("Кот и ток — разные слова. Это длинный текст для проверки различия хешей.")
    kot = next((m for m in graph.modes.values()
                if m.content == "кот" and m.role == "noun"), None)
    tok = next((m for m in graph.modes.values()
                if m.content == "ток" and m.role == "noun"), None)
    assert kot is not None and tok is not None
    assert kot.hash != tok.hash
    print(f"✅ «кот» ({kot.hash[:8]}...) ≠ «ток» ({tok.hash[:8]}...)")


def test_symmetric_resonance():
    graph = build_field("Кот мяукает громко. Пёс лает тихо. Это длинный текст для проверки симметрии резонанса.")
    kot = next((m for m in graph.modes.values()
                if m.content == "кот" and m.role == "noun"), None)
    ko = next((m for m in graph.modes.values()
               if m.content == "ко" and m.role == "syllable"), None)
    assert kot is not None and ko is not None
    assert graph.resonance([ko], kot) == 1
    assert graph.resonance([kot], ko) == 1
    print("✅ Симметрия: forward=1, backward=1")


def test_build_time():
    t0 = time.time()
    graph = build_field(TEXT_TEST)
    elapsed = time.time() - t0
    print(f"\n⏱️ Сборка поля: {elapsed*1000:.2f} мс ({len(graph)} мод)")


def test_build_time_journal():
    path = Path("JOURNAL.md")
    if not path.exists():
        print("\n⚠️ JOURNAL.md не найден — пропускаю")
        return
    text = path.read_text(encoding="utf-8", errors="ignore")
    t0 = time.time()
    graph = build_field(text)
    elapsed = time.time() - t0
    print(f"\n⏱️ Сборка поля из JOURNAL.md: {elapsed:.2f} сек ({len(graph)} мод, {len(text)} символов)")


if __name__ == "__main__":
    print("=" * 60)
    print("ТЕСТ voice/builder.py — СБОРКА ПОЛЯ ИЗ ТЕКСТА")
    print("=" * 60)

    test_all_layers_created()
    test_parents_links()
    test_determinism()
    test_kot_ne_tok()
    test_symmetric_resonance()
    test_build_time()
    test_build_time_journal()

    print("\n" + "=" * 60)
    print("✅ ВСЕ ТЕСТЫ ПРОЙДЕНЫ")
    print("=" * 60)