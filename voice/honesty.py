# -*- coding: utf-8 -*-
# voice/honesty.py — «совп. N» для голоса: покрытие ответа блоками памяти.
#
# Идея: мост подтверждает, что блоки найдены в поле (совп. N).
# honesty подтверждает, что ответ модели ВЫРОС из этих блоков:
# ответ режется на n-граммы в стемах (6..1) и проверяется на вхождение
# в стемовую запись того блока, который модель видела.
# Совпавшие граммы -> цитаты. Непокрытое -> сироты (кандидаты дорисовки).
#
# Использование:
#   from honesty import report, cover
#   report(answer, block)          # печать отчёта в консоль
#   info = cover(answer, block)    # словарь: coverage, orphans, quotes

import re

WORD_RE = re.compile(r"[а-яёa-z0-9]+", re.IGNORECASE)
FOREIGN_RE = re.compile(
    r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]+")

# Окончания — как в мосте (лёгкий стеммер).
_ENDINGS = tuple(sorted({
    "иями", "ями", "ами", "ах", "ях", "ам", "ям", "ой", "ей", "ый", "ий",
    "ая", "яя", "ое", "ее", "ые", "ие", "ым", "им", "ом", "ем", "ую", "юю",
    "ого", "его", "ому", "ему", "ых", "их", "ов", "ев", "ешь", "ишь", "ет",
    "ит", "ут", "ют", "ат", "ят", "ла", "ло", "ли", "ся", "сь",
    "а", "я", "ы", "и", "у", "ю", "е", "о", "ь",
}, key=len, reverse=True))


def _stem(word):
    for suf in _ENDINGS:
        if word.endswith(suf) and len(word) - len(suf) >= 3:
            return word[: len(word) - len(suf)]
    return word


def _norm(text):
    return [_stem(w.lower()) for w in WORD_RE.findall(str(text)) if len(w) >= 2]


MAX_N = 6   # самая длинная проверяемая фраза (слов)
MIN_LEN_ORPHAN = 4          # сироты короче не печатаем (шум)
QUOTE_MIN = 2               # цитата — покрытый кусок не короче 2 слов
GOOD, MID = 0.80, 0.50 # пороги вердикта (BAD не нужен: вердикт по GOOD/MID)


def cover(answer, block):
    """Покрытие ответа блоком. Возвращает словарь с вердиктом."""
    a = _norm(answer)
    b = _norm(block)
    foreign = FOREIGN_RE.findall(str(answer))
    if not a:
        verdict = ("СМЕШАННЫЙ ЯЗЫК (срыв: %d фрагм.)" % len(foreign)
                   if foreign else "ПУСТОЙ ОТВЕТ")
        return {"coverage": 0.0, "orphans": [], "quotes": [],
                "foreign": foreign, "verdict": verdict}
    bset = set(b)
    bjoin = "\x00".join(b)
    covered = [False] * len(a)
    i = 0
    while i < len(a):
        matched = 0
        for n in range(min(MAX_N, len(a) - i), 0, -1):
            gram = a[i:i + n]
            if n >= 2:
                if "\x00".join(gram) in bjoin:
                    matched = n
                    break
            else:
                w = gram[0]
                if w in bset or any(
                        len(w) >= 4 and (x.startswith(w) or w.startswith(x))
                        for x in bset):
                    matched = 1
                    break
        if matched:
            for j in range(i, i + matched):
                covered[j] = True
            i += matched
        else:
            i += 1

    # цитаты: максимальные покрытые куски
    quotes, i = [], 0
    while i < len(a):
        if covered[i]:
            j = i
            while j < len(a) and covered[j]:
                j += 1
            if j - i >= QUOTE_MIN:
                quotes.append(" ".join(a[i:j]))
            i = j
        else:
            i += 1

    orphans = sorted({a[k] for k in range(len(a))
                      if not covered[k] and len(a[k]) >= MIN_LEN_ORPHAN})
    cov = sum(covered) / len(a)
    if cov >= GOOD:
        verdict = "ГОЛОС В ПАМЯТИ"
    elif cov >= MID:
        verdict = "ПЕРЕПЕВ С ДОРИСОВКОЙ"
    else:
        verdict = "ЗА ПРЕДЕЛАМИ ПАМЯТИ"
    if foreign:
        verdict = "СМЕШАННЫЙ ЯЗЫК (срыв: %d фрагм.)" % len(foreign)
    return {"coverage": cov, "orphans": orphans, "quotes": quotes,
            "foreign": foreign, "verdict": verdict}


def report(answer, block, tag=""):
    info = cover(answer, block)
    if tag:
        print(tag)
    print("Честность: покрытие %d%% | %s"
          % (round(info["coverage"] * 100), info["verdict"]))
    if info["quotes"]:
        print("  цитаты из памяти: %s" % "; ".join(info["quotes"][:6]))
    if info["orphans"]:
        print("  сироты (не в блоке): %s" % ", ".join(info["orphans"][:12]))
    if info.get("foreign"):
        print("  НЕ-РУССКИЙ ТЕКСТ: %d фрагментов — срыв с промпта!"
              % len(info["foreign"]))    
    return info


if __name__ == "__main__":
    import sys
    if len(sys.argv) >= 3:
        report(open(sys.argv[1], encoding="utf-8").read(),
               open(sys.argv[2], encoding="utf-8").read())
    else:
        print("Использование: python honesty.py answer.txt block.txt")
