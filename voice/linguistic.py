# voice/linguistic.py
"""
Linguistic — база TEES-обменов через хеши. Без семантики.

Обмен = пара окончаний: source_ending → receiver_ending.
Хеш обмена = sha256(source_ending + "\x00" + receiver_ending).
Проверка: есть ли обмен в базе?

Без семантики. Только структура. Детерминизм.
"""

from __future__ import annotations

import hashlib
from typing import Optional, Set, Tuple


# ----------------------------------------------------------------------
# Базовые русские обмены (ручные, не эмерджентные)
# ----------------------------------------------------------------------

BASE_EXCHANGES: Set[Tuple[str, str]] = {
    # Существительные: падежи (2-символьные окончания)
    ("от", "та"), ("от", "ту"), ("от", "ом"),   # кот → кота, коту, котом
    ("ок", "ка"), ("ок", "ку"), ("ок", "ом"),   # поток → потока, потоку, потоком
    ("ец", "ца"), ("ец", "цу"), ("ец", "ом"),   # конец → конца, концу, концом
    ("а", "ы"), ("а", "и"),                     # трава → травы, травы
    ("я", "и"), ("я", "е"),                     # земля → земли, земле
    ("о", "а"), ("е", "я"),                     # окно → окна, море → моря
    ("ь", "и"), ("й", "я"),                     # дверь → двери, край → края
    # Прилагательные (2-символьные)
    ("ая", "ой"), ("ая", "ую"),                 # красная → красной, красную
    ("яя", "ей"), ("яя", "юю"),                 # синяя → синей, синюю
    ("ый", "го"), ("ый", "му"),                 # быстрый → быстрого, быстрому
    ("ий", "го"), ("ий", "му"),                 # синий → синего, синему
    ("ое", "го"), ("ое", "му"),                 # красное → красного, красному
    ("ее", "го"), ("ее", "му"),                 # синее → синего, синему
    # Глаголы (2-символьные)
    ("ть", "л"), ("ть", "ла"), ("ть", "ло"), ("ть", "ли"),
    ("ет", "ут"), ("ет", "ют"), ("ит", "ат"), ("ит", "ят"),
    # Множественное число
    ("ы", "ов"), ("и", "ов"),
    # Английский (базовые)
    ("er", "rs"), ("er", "ng"), ("ed", "ng"), ("s", ""),
}


def _exchange_hash(source_ending: str, receiver_ending: str) -> str:
    """Хеш обмена: sha256(source_ending + \x00 + receiver_ending)."""
    payload = source_ending + "\x00" + receiver_ending
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _word_ending(word: str) -> str:
    """Последние 2 символа слова (или 1, если слово короткое)."""
    if len(word) >= 2:
        return word[-2:]
    elif len(word) == 1:
        return word
    return ""


def find_exchange(
    word_a: str,
    word_b: str,
    extra_exchanges: Optional[Set[Tuple[str, str]]] = None,
) -> Optional[Tuple[str, str]]:
    """
    Найти обмен между word_a и word_b. СИММЕТРИЧНЫЙ.

    Проверяет:
    1. Прямой обмен (a → b) на двух уровнях: 2 символа, 1 символ.
    2. Обратный обмен (b → a) — если прямого нет.

    Возвращает: (source_ending, receiver_ending) или None.
    """
    if word_a == word_b:
        return None

    def _check(src: str, dst: str) -> Optional[Tuple[str, str]]:
        # Уровень 2 символа
        if len(src) >= 2 and len(dst) >= 2:
            end_s = src[-2:]
            end_d = dst[-2:]
            if end_s != end_d:
                if (end_s, end_d) in BASE_EXCHANGES:
                    return (end_s, end_d)
                if extra_exchanges and (end_s, end_d) in extra_exchanges:
                    return (end_s, end_d)
        # Уровень 1 символ
        if len(src) >= 1 and len(dst) >= 1:
            end_s = src[-1:]
            end_d = dst[-1:]
            if end_s != end_d:
                if (end_s, end_d) in BASE_EXCHANGES:
                    return (end_s, end_d)
                if extra_exchanges and (end_s, end_d) in extra_exchanges:
                    return (end_s, end_d)
        return None

    # 1. Прямой
    result = _check(word_a, word_b)
    if result:
        return result

    # 2. Обратный
    result = _check(word_b, word_a)
    if result:
        return result

    return None

    # 1. Точное совпадение в базе
    if (end_a, end_b) in BASE_EXCHANGES:
        return (end_a, end_b)

    # 2. Дополнительные
    if extra_exchanges and (end_a, end_b) in extra_exchanges:
        return (end_a, end_b)

    # 3. По хешу — проверка, есть ли обмен
    # (пока — просто база, хеш для будущего)
    for src, dst in BASE_EXCHANGES:
        if _exchange_hash(src, dst) == _exchange_hash(end_a, end_b):
            return (src, dst)

    return None


def validate_exchange(
    word_a: str,
    word_b: str,
    extra_exchanges: Optional[Set[Tuple[str, str]]] = None,
) -> bool:
    """
    Проверить: word_a и word_b — валидный TEES-обмен?

    Возвращает: True, если обмен найден, иначе False.
    """
    if word_a == word_b:
        return True
    return find_exchange(word_a, word_b, extra_exchanges) is not None