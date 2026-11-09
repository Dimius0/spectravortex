# voice/builder.py
"""
Builder — сборка поля (графа мод) из текста.

Слои (7):
    0.1  — буквы/символы
    0.3  — слоги/морфемы
    1.0  — слова
    3.0  — словосочетания
    10.0 — предложения
    30.0 — абзацы
    100.0 — весь текст

Принципы:
- Структура первична. Content — идентичность (входит в hash).
- Связи между слоями — через parents (сразу, не потом).
- Детерминизм: те же слова → те же хеши.
- frozen (0.1, 0.3, 1.0) — не создают новые узлы без нужды.
- growing (3.0, 10.0, 30.0, 100.0) — создают узлы.

Без спектров. Без фаз. Без random. Без нормировки.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from voice.graph import Graph
from voice.mode import Mode


# ============================================================================
# УТИЛИТЫ
# ============================================================================

def _split_chars(text: str) -> List[str]:
    """Буквы/символы (без пробелов и знаков препинания)."""
    return [ch for ch in text if ch.isalpha()]


def _split_syllables(text: str) -> List[str]:
    """
    Слоги/морфемы — эвристика: группы согласная+гласная.

    Простая эвристика: слово «кот» → «кот» (один слог).
    «молоко» → «мо», «ло», «ко».
    """
    vowels = "аеёиоуыэюя"
    syllables = []
    for word in re.findall(r"[а-яёa-z]+", text.lower()):
        current = ""
        for ch in word:
            current += ch
            if ch in vowels:
                syllables.append(current)
                current = ""
        if current:
            syllables.append(current)
    return syllables


def _split_words(text: str) -> List[str]:
    """Слова (без цифр и знаков)."""
    return re.findall(r"[а-яёa-z]+", text.lower())


def _split_phrases(text: str, group_size: int = 3) -> List[str]:
    """Словосочетания (группы по group_size слов)."""
    words = _split_words(text)
    return [" ".join(words[i:i + group_size])
            for i in range(0, len(words), group_size)
            if len(words[i:i + group_size]) == group_size]


def _split_sentences(text: str) -> List[str]:
    """Предложения (по .!?)."""
    sentences = re.split(r"[.!?]+", text)
    return [s.strip() for s in sentences if len(s.strip()) > 10]


def _split_paragraphs(text: str) -> List[str]:
    """Абзацы (по пустым строкам)."""
    paragraphs = re.split(r"\n\s*\n", text)
    return [p.strip() for p in paragraphs if len(p.strip()) > 50]


def _guess_role(word: str) -> str:
    """
    Эвристика роли слова.

    Не «семантика». А — структура:
    - глагол: заканчивается на -ть, -т, -л, -ет, -ит, -ют, -ят, -ат
    - прилагательное: -ый, -ий, -ой, -ая, -яя, -ое, -ее, -ые, -ие
    - предлог: короткое (1-3 буквы), в known_routers
    - иначе — существительное
    """
    w = word.lower()

    # Предлоги/связки
    routers = {
        "в", "во", "на", "с", "со", "к", "ко", "по", "из", "от", "для",
        "без", "над", "под", "об", "обо", "при", "за", "до", "через",
        "между", "перед", "о", "у", "около", "вокруг", "после", "про",
        "ради", "сквозь", "вдоль",
    }
    if w in routers:
        return "router"

    # Глаголы
    if w.endswith(("ть", "ться", "ти", "чь")):
        return "verb"
    if re.search(r"(л|ла|ло|ли|лся|лась|лось|лись)$", w):
        return "verb"
    if re.search(r"(ет|ёт|ит|ют|ут|ят|ат|ешь|ёшь|ишь)$", w):
        return "verb"

    # Прилагательные
    if w.endswith(("ый", "ий", "ой", "ая", "яя", "ое", "ее", "ые", "ие")):
        return "adjective"

    # Существительное
    return "noun"


# ============================================================================
# СЛОИ
# ============================================================================

def _layer_chars(text: str, graph: Graph) -> List[Mode]:
    """
    Слой 0.1 — буквы.

    frozen: не создают новые узлы без нужды.
    Но каждая буква — своя мода (content разный → hash разный).
    """
    chars = _split_chars(text)
    modes = []
    for ch in chars:
        mode = graph.add(Mode(
            hash="",
            parents=[],
            role="letter",
            content=ch.lower(),
        ))
        modes.append(mode)
    return modes


def _layer_syllables(
    text: str,
    graph: Graph,
    char_modes: List[Mode],
) -> List[Mode]:
    """
    Слой 0.3 — слоги.

    parents = буквы (по content).
    frozen: не создают новые узлы без нужды.
    """
    # Индекс букв по content
    char_by_content: Dict[str, Mode] = {m.content: m for m in char_modes}

    syllables = _split_syllables(text)
    modes = []
    for syl in syllables:
        # parents — буквы этого слога
        parent_hashes = []
        for ch in syl:
            if ch in char_by_content:
                parent_hashes.append(char_by_content[ch].hash)
        mode = graph.add(Mode(
            hash="",
            parents=parent_hashes,
            role="syllable",
            content=syl,
        ))
        modes.append(mode)
    return modes


def _layer_words(text, graph, syllable_modes):
    """Слой 1.0 — слова. parents = слоги (по подстрокам)."""
    syl_by_content = {m.content: m for m in syllable_modes}
    words = _split_words(text)
    modes = []
    for word in words:
        parent_hashes = []
        seen = set()
        for i in range(len(word)):
            for j in range(i + 2, min(i + 5, len(word) + 1)):
                sub = word[i:j]
                if sub in syl_by_content and sub not in seen:
                    seen.add(sub)
                    parent_hashes.append(syl_by_content[sub].hash)
        if not parent_hashes:
            continue
        mode = graph.add(Mode(
            hash="", parents=parent_hashes,
            role=_guess_role(word), content=word,
        ))
        modes.append(mode)
    return modes



def _layer_phrases(text, graph, word_modes):
    """Слой 3.0 — словосочетания. parents = слова (по подстрокам)."""
    word_by_content = {m.content: m for m in word_modes}
    phrases = _split_phrases(text)
    modes = []
    for phrase in phrases:
        parent_hashes = []
        seen = set()
        for w in phrase.split():
            if w in word_by_content and w not in seen:
                seen.add(w)
                parent_hashes.append(word_by_content[w].hash)
        if not parent_hashes:
            continue
        mode = graph.add(Mode(
            hash="", parents=parent_hashes,
            role="phrase", content=phrase,
        ))
        modes.append(mode)
    return modes


def _layer_sentences(text, graph, phrase_modes, word_modes):
    """Слой 10.0 — предложения. parents = фразы + слова (индекс по 1-му слову)."""
    word_by_content = {m.content: m for m in word_modes}

    # Индекс: первое слово фразы → список фраз
    phrase_by_first: Dict[str, List[Mode]] = {}
    for m in phrase_modes:
        parts = m.content.split()
        if parts:
            phrase_by_first.setdefault(parts[0], []).append(m)

    sentences = _split_sentences(text)
    modes = []
    for sentence in sentences:
        parent_hashes = []
        seen = set()
        sentence_lower = sentence.lower()

        # Фразы: только те, чьё первое слово есть в предложении
        for w in sentence_lower.split():
            w_clean = w.strip(".,!?;:")
            for mode in phrase_by_first.get(w_clean, []):
                if mode.content in sentence_lower and mode.hash not in seen:
                    seen.add(mode.hash)
                    parent_hashes.append(mode.hash)

        # Если фраз нет — слова
        if not parent_hashes:
            for w in sentence_lower.split():
                w_clean = w.strip(".,!?;:")
                if w_clean in word_by_content and word_by_content[w_clean].hash not in seen:
                    seen.add(word_by_content[w_clean].hash)
                    parent_hashes.append(word_by_content[w_clean].hash)

        if not parent_hashes:
            continue
        mode = graph.add(Mode(
            hash="", parents=parent_hashes,
            role="sentence", content=sentence,
        ))
        modes.append(mode)
    return modes


def _layer_paragraphs(text, graph, sentence_modes):
    """Слой 30.0 — абзацы. parents = предложения (индекс по 1-му слову)."""
    # Индекс: первое слово предложения → список предложений
    sentence_by_first: Dict[str, List[Mode]] = {}
    for m in sentence_modes:
        parts = m.content.split()
        if parts:
            first = parts[0].lower().strip(".,!?;:")
            sentence_by_first.setdefault(first, []).append(m)

    paragraphs = _split_paragraphs(text)
    modes = []
    for paragraph in paragraphs:
        parent_hashes = []
        seen = set()
        paragraph_lower = paragraph.lower()
        for w in paragraph_lower.split():
            w_clean = w.strip(".,!?;:")
            for mode in sentence_by_first.get(w_clean, []):
                if mode.content in paragraph and mode.hash not in seen:
                    seen.add(mode.hash)
                    parent_hashes.append(mode.hash)
        if not parent_hashes:
            continue
        mode = graph.add(Mode(
            hash="", parents=parent_hashes,
            role="paragraph", content=paragraph,
        ))
        modes.append(mode)
    return modes


def _layer_text(
    text: str,
    graph: Graph,
    paragraph_modes: List[Mode],
) -> Optional[Mode]:
    """
    Слой 100.0 — весь текст.

    parents = абзацы (по content).
    growing: создаёт узел (один).
    """
    if not paragraph_modes:
        return None
    parent_hashes = [m.hash for m in paragraph_modes]
    mode = graph.add(Mode(
        hash="",
        parents=parent_hashes,
        role="text",
        content=text,
    ))
    return mode


# ============================================================================
# ГЛАВНАЯ ФУНКЦИЯ
# ============================================================================

def build_field(
    text: str,
    graph: Optional[Graph] = None,
    layers: Optional[List[str]] = None,
) -> Graph:
    """
    Собрать поле (граф мод) из текста.

    Параметры:
        text — исходный текст.
        graph — существующий граф.
        layers — список слоёв. None = все 7.
                 ["syllable", "word", "phrase", "sentence"] = только 4.

    Возвращает: Graph (поле).
    """
    if graph is None:
        graph = Graph()

    # Все слои по умолчанию
    if layers is None:
        layers = ["char", "syllable", "word", "phrase",
                  "sentence", "paragraph", "text"]

    # Слой 0.1 — буквы
    char_modes = _layer_chars(text, graph) if "char" in layers else []

    # Слой 0.3 — слоги
    syllable_modes = (
        _layer_syllables(text, graph, char_modes)
        if "syllable" in layers else []
    )

    # Слой 1.0 — слова
    word_modes = (
        _layer_words(text, graph, syllable_modes)
        if "word" in layers and syllable_modes else []
    )

    # Слой 3.0 — словосочетания
    phrase_modes = (
        _layer_phrases(text, graph, word_modes)
        if "phrase" in layers and word_modes else []
    )

    # Слой 10.0 — предложения
    sentence_modes = (
        _layer_sentences(text, graph, phrase_modes, word_modes)
        if "sentence" in layers and (phrase_modes or word_modes) else []
    )

    # Слой 30.0 — абзацы
    paragraph_modes = (
        _layer_paragraphs(text, graph, sentence_modes)
        if "paragraph" in layers and sentence_modes else []
    )

    # Слой 100.0 — весь текст
    if "text" in layers and paragraph_modes:
        _layer_text(text, graph, paragraph_modes)

    return graph