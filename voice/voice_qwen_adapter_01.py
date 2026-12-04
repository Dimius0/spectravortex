# -*- coding: utf-8 -*-
# voice/field_bridge.py — мост: готовое поле (conversations_layers_full) -> промпт LLM.
#
# Родословная:
#   voice/bridge.py  — контракт: ask() / follow_up() / parse_directive(),
#                      SYSTEM, build_prompt, фильтры noise/code. Контракт не менялся:
#                      вопрос -> ветви -> промпт, модель вправе говорить
#                      «ветвь 2, копай глубже 5», «стоп».
#   build_word_index — обходная связность поверх живых sentence-мод:
#                      word_index(word, sentence_hash). Рёбра mode_parents висячие
#                      (диагноз разведки-2: 0 из 4000 в пробе), мост их НЕ использует.
#
# Ранжирование: IDF (редкость слова) + покрытие запроса >= 2 слов.
#               Частые слова («поле», «и») тянут слабо, редкие («незабывайка») сильно.
# Фильтрация:   лог-мусор -> мимо, код -> помечаем [code], не выбрасываем.
#
# Отличие от voice/bridge.py (честно, для журнала):
#   follow_up «копай глубже» — здесь НЕ спуск по графу (родителей нет),
#   а расширение запроса словами из найденных ветвей + пересчёт десанта.
#   Глубина выражается в словах, не в уровнях графа.
#
# Запуск:   python voice/field_bridge.py --ask "что такое поле"
# Из кода:  from voice.field_bridge import ask, follow_up, parse_directive
# Режим:    только чтение (PRAGMA query_only=ON), БД не меняет.

import math
import re
import sqlite3
import sys
import time

DB_PATH = r"C:\conversations_layers_full.db"
WORD_RE = re.compile(r"[а-яёa-z0-9]+", re.IGNORECASE)

MIN_WORD_LEN = 3        # короче — стоп-слова и мусор
POSTINGS_CAP = 20000    # потолок постингов на слово (страховка от «поле»)
TOP_FETCH = 200         # кандидатов на пересчёт с текстом
BRANCHES = 3            # ветвей в блоке — как в voice/bridge
PER_BRANCH = 4          # предложений на ветвь

_STOP = ("и", "в", "не", "что", "как", "а", "на", "с", "по", "из",
         "это", "the", "для", "мы", "ты", "он", "она", "они")

SYSTEM = """Ты отвечаешь на вопрос пользователя, опираясь на блоки памяти из поля.

Блоки памяти — это предложения из архива диалогов, найденные по точкам десанта.
Они могут быть обрывочными и не связанными между собой. Правила:
1. Отвечай только на основе блоков. Не придумывай то, чего в них нет.
2. Если блоков мало для полного ответа — скажи прямо, чего не хватает.
3. Не пересказывай блоки целиком: собери из них связный ответ.
4. Если блоки (ВЕТВЬ 1, ВЕТВЬ 2, ...) ведут в разные стороны — не выбирай
   одну сам. Кратко перечисли, какие ветви видишь, и спроси, в какую копать.
"""


def build_prompt(question: str, block: str) -> str:
    return (f"{SYSTEM}\n---\nПоле вернуло окрестность вокруг точки десанта."
            f"\n\n{block}\n---\nВопрос пользователя: {question}")


# ------------------------------------------------ фильтры (из voice/bridge.py)

_NOISE_PATTERNS = (
    re.compile(r"[=\-]{5,}"),
    re.compile(r"\bjson\b", re.I),
    re.compile(r"\bTrue\b|\bFalse\b|\bNone\b"),
    re.compile(r"\d{4}[-/]\d{2}[-/]\d{2}"),
    re.compile(r"\[\w+\s+\d{2}:\d{2}:\d{2}"),
    re.compile(r"^#{1,6}\s"),
    re.compile(r"^\W*$"),
)
_KEYVAL = re.compile(r"['\"]?\w+['\"]?\s*[:=]")

_CODE_HINTS = (
    re.compile(r"\bdef\s+\w+\("),
    re.compile(r"\bimport\s+\w+"),
    re.compile(r"\bopen\s*\("),
    re.compile(r"\bpython\s+-m\s+"),
    re.compile(r"\bprint\s*\("),
    re.compile(r"\bif\s+.+:\s*$"),
    re.compile(r"\w+\.\w+\("),
    re.compile(r"^\s*(from|with|for|while|class)\s"),
)


def _is_noise(text: str) -> bool:
    """Лог-мусор: даты, таймстампы, key=val, таблицы-разделители."""
    s = " ".join(str(text).split())
    if not s:
        return True
    if len(_KEYVAL.findall(s)) >= 2:
        return True
    if sum(ch.isdigit() for ch in s) > len(s) * 0.4:
        return True
    return any(p.search(s) for p in _NOISE_PATTERNS)


def _looks_like_code(text: str) -> bool:
    s = " ".join(str(text).split())
    return any(p.search(s) for p in _CODE_HINTS)


def _tag(text: str) -> str:
    """Код — память проекта: помечаем [code], не выбрасываем."""
    return "[code]" if _looks_like_code(text) else "[sentence]"


# ------------------------------------------------------------------ подключение

def _connect(db_path=DB_PATH):
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA query_only=ON")
    conn.execute("PRAGMA cache_size=-200000")   # ~200 МБ page cache
    return conn


def _extract_words(text: str) -> list:
    return [w for w in set(WORD_RE.findall(text.lower()))
            if len(w) >= MIN_WORD_LEN]


def _n_sentences(cur) -> int:
    return cur.execute(
        "SELECT COUNT(*) FROM modes WHERE role='sentence'").fetchone()[0]


def _df(cur, word: str) -> int:
    """Сколько предложений содержат слово."""
    return cur.execute(
        "SELECT COUNT(*) FROM word_index WHERE word = ?", (word,)).fetchone()[0]


# ---------------------------------------------------------------------- десант

def _desant(cur, query_words, n_docs, extra_words=()):
    """
    Слова -> постинги -> скор (IDF) -> покрытие >= 2 -> фильтр шума -> ветви.
    Возвращает (hits, word_df). hits: [(hash, content, score, coverage), ...]
    Детерминизм постингов: внутри LIMIT порядок не гарантирован; для
    бит-в-бит сверок добавьте ORDER BY sentence_hash (ценой секунд).
    """
    qwords = list(dict.fromkeys(list(query_words) + list(extra_words)))
    postings = {}          # sentence_hash -> сумма IDF
    hsets = {}             # word -> set(sentence_hash) для покрытия
    word_df = {}

    for w in qwords:
        df = _df(cur, w)
        word_df[w] = df
        if df == 0:
            continue
        score = math.log(n_docs / df)
        cur.execute(
            "SELECT sentence_hash FROM word_index WHERE word = ? LIMIT ?",
            (w, POSTINGS_CAP))
        hset = {h for (h,) in cur.fetchall()}
        hsets[w] = hset
        for h in hset:
            postings[h] = postings.get(h, 0.0) + score

    if not postings:
        return [], word_df

    top = sorted(postings.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_FETCH]
    hashes = [h for h, _ in top]

    # покрытие: сколько слов запроса реально сидит в предложении
    covered = {}
    for w, hset in hsets.items():
        for h in hashes:
            if h in hset:
                covered[h] = covered.get(h, 0) + 1

    qs = ",".join("?" * len(hashes))
    cur.execute(f"SELECT hash, content FROM modes WHERE hash IN ({qs})", hashes)
    texts = dict(cur.fetchall())

    hits = []
    for h, base in top:
        cov = covered.get(h, 0)
        if cov < 2:                       # одно совпадение — чаще случайность
            continue
        content = texts.get(h, "")
        if _is_noise(content):
            continue
        hits.append((h, content, base * cov, cov))
    hits.sort(key=lambda r: (-r[2], r[0]))
    return hits, word_df


def _render_block(hits, word: str) -> str:
    """Блок ветвей: [ПОЛЕ] + ВЕТВЬ 1..N по PER_BRANCH предложений. Код — [code]."""
    lines = ["[ПОЛЕ] точка десанта: «%s»" % word]
    for i, (h, content, _s, cov) in enumerate(hits):
        bi = i // PER_BRANCH + 1
        if i % PER_BRANCH == 0:
            lines.append("[ВЕТВЬ %d]" % bi)
        content = " ".join(content.split())
        lines.append("  %s (%d сл.) %s" % (_tag(content), cov, content[:180]))
    return "\n".join(lines)


# ------------------------------------------------------------------- контракт

def ask(question: str, db_path=DB_PATH) -> dict:
    """Контракт voice/bridge: вопрос -> ветви -> промпт. Бэкенд — готовое поле."""
    t0 = time.time()
    conn = _connect(db_path)
    cur = conn.cursor()
    n_docs = _n_sentences(cur)

    words = _extract_words(question)
    hits, word_df = _desant(cur, words, n_docs)

    r = {
        "question": question,
        "words": word_df,
        "hits": hits,
        "word": None,
        "block": None,
        "prompt": None,
        "status": "не найдено",
        "ms": int((time.time() - t0) * 1000),
        "params": {"branches": BRANCHES, "per_branch": PER_BRANCH,
                   "POSTINGS_CAP": POSTINGS_CAP, "TOP_FETCH": TOP_FETCH},
    }
    if not hits:
        conn.close()
        return r

    meaningful = [w for w in question.lower().split() if w not in _STOP]
    r["word"] = meaningful[0] if meaningful else question.split()[0]
    r["block"] = _render_block(hits[:BRANCHES * PER_BRANCH], r["word"])
    r["prompt"] = build_prompt(question, r["block"])
    r["status"] = "плацдарм"
    conn.close()
    return r


# ------------------------------------------------- директивы (из voice/bridge)

_RE_BRANCH = re.compile(r"ветв[ьиь]\s*(\d+)", re.I)
_RE_DEEP = re.compile(r"глуб(?:же|ину)\s*(?:на\s*)?(\d+)?", re.I)
_RE_STOP = re.compile(r"\bстоп\b|\bдостаточно\b|\bостановись\b", re.I)


def parse_directive(text: str) -> dict:
    """Из ответа модели: выбранная ветвь, глубина, стоп."""
    d = {}
    m = _RE_BRANCH.search(text)
    if m:
        d["branch"] = int(m.group(1))
    m = _RE_DEEP.search(text)
    if m:
        d["deeper"] = int(m.group(1)) if m.group(1) else 2
    if _RE_STOP.search(text):
        d["stop"] = True
    return d


def follow_up(question: str, prev: dict, directive: dict,
              db_path=DB_PATH) -> dict:
    """
    «Копай глубже» на готовом поле: из найденных ветвей берём редкие слова
    (df < n_docs/50, не из запроса), добавляем к запросу и пересчитываем десант.
    Выборка сужается — это и есть глубина на индексном поле.
    """
    if directive.get("stop") or not prev.get("hits"):
        return prev
    conn = _connect(db_path)
    cur = conn.cursor()
    n_docs = _n_sentences(cur)
    deeper = directive.get("deeper", 2)
    quota = deeper * 3

    extra = []
    seen_query = set(prev.get("words") or {})
    for h, content, _s, _c in prev["hits"]:
        for w in _extract_words(content):
            if w in seen_query or w in extra:
                continue
            df = _df(cur, w)
            if df and n_docs / df > 50:      # редкое: встречается реже 1 из 50
                extra.append(w)
                seen_query.add(w)
            if len(extra) >= quota:
                break
        if len(extra) >= quota:
            break

    hits, word_df = _desant(cur, list(prev.get("words") or {}), n_docs,
                            extra_words=extra)
    conn.close()
    if not hits:
        return prev

    r = dict(prev)
    r["hits"] = hits
    r["words"] = dict(r.get("words") or {})
    r["words"].update(word_df)
    r["block"] = _render_block(hits[:BRANCHES * PER_BRANCH],
                               prev.get("word") or "?")
    r["prompt"] = build_prompt(question, r["block"])
    r["status"] = "плацдарм·глубже"
    return r


# --------------------------------------------------------------------- CLI

def main():
    args = sys.argv[1:]
    q = None
    if "--ask" in args:
        q = args[args.index("--ask") + 1]
    if not q:
        print('Использование: python voice/field_bridge.py --ask "вопрос"')
        return
    r = ask(q)
    print("Статус: %s | %d мс" % (r["status"], r["ms"]))
    print("Слова запроса (df): %s" % r["words"])
    if r["block"]:
        print("-" * 60)
        print(r["block"])
        print("-" * 60)
        print("ПРОМПТ (первые 1200 симв.):")
        print(r["prompt"][:1200])
    else:
        print("Поле не нашло точку десанта. Слова: %s" % r["words"])


if __name__ == "__main__":
    main()
