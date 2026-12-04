# -*- coding: utf-8 -*-
# voice/field_bridge.py — мост: готовое поле (conversations_layers_full) -> промпт LLM.
#
# ВЕРСИЯ 2.4.2 (фикс ядра панели, 27.11.2026):
#   [14] content_of: распаковка 'for c, *_' по СТРОКЕ контента рвала её
#        на первый символ — ядро консенсуса печаталось однобуквенным.
#        Теперь content_of[h] = x[1] напрямую.
#
# ВЕРСИЯ 2.4.1 (CLI-фикс панели, 27.11.2026):
#   [13] Вопрос можно давать прямо после --panel:
#            python field_bridge.py --panel "что такое поле"
#            python field_bridge.py --panel 5 "что такое поле"
#        (раньше --panel брал вопрос только из --ask — «Использование» без него).
#
# ВЕРСИЯ 2.4 (режимы памяти, по инсайту «вариативный детерминизм» 27.11.2026):
#   [11] Полный детерминизм — РЕЖИМ: --deterministic снимает LIMIT-срез
#        постингов (вариативность имеет ровно один источник — срез).
#        IDF, покрытие, дедуп и сортировка (-score, hash) и так
#        детерминированы. Тот же вопрос -> тот же блок, бит-в-бит.
#        База — поле, которое дышит; детерминизм включается явно.
#   [12] Панельный режим с АДАПТИВНЫМ числом прогонов: panel_adaptive()
#        снимает срезы подряд и меряет НОВИЗНУ (доля хешей, не бывших
#        в предыдущих). Два прогона подряд с новизной ниже порога — стоп:
#        окрестность исчерпана, воспоминание полное. Пересечение всех
#        срезов — ЯДРО КОНСЕНСУСА, расхождение — ФУРКАЦИОННЫЕ ХВОСТЫ.
#        В детерминистском режиме новизна второго прогона = 0, панель
#        сворачивается сама: режимы согласованы.
#
# ВЕРСИЯ 2.3: [9] кап IDF (форма не дороже точного слова), [10] салат-порог
#   ослаблен (0.55 при >= 10 слов — нормальные русские предложения живы).
# ВЕРСИЯ 2.2: [6] морфология запроса (стем -> формы -> lookup), [7] Ё<->Е,
#   [8] фразовый бонус (пересечение концептов + смежность, скор x3).
# ВЕРСИЯ 2: [1] якорь — самое редкое осмысленное слово, [2] дедуп,
#   [3] анти-салат, [4] честная подпись (совп. N), [5] порог покрытия.
#
# Родословная: voice/bridge.py (контракт ask/follow_up/parse_directive)
# + build_word_index (обходная связность; рёбра mode_parents висячие).
#
# Запуск:   python voice/field_bridge.py --ask "что такое поле"
#           python voice/field_bridge.py --panel "что такое поле" [N]
# Из кода:  from voice.field_bridge import ask, follow_up, panel_adaptive
# Режим:    только чтение (PRAGMA query_only=ON), БД не меняет.

import math
import re
import sqlite3
import sys
import time

DB_PATH = r"C:\conversations_layers_full.db"
WORD_RE = re.compile(r"[а-яёa-z0-9]+", re.IGNORECASE)

MIN_WORD_LEN = 3        # короче — стоп-слова и мусор
POSTINGS_CAP = 20000    # потолок постингов на слово-форму (в вариативном режиме)
TOP_FETCH = 200         # кандидатов на пересчёт с текстом
BRANCHES = 3            # ветвей в блоке — как в voice/bridge
PER_BRANCH = 4          # предложений на ветвь
MIN_COVERAGE = 2        # концептов запроса в предложении; 1 концепт -> 1
MAX_TEXT = 180          # обрезка предложения в блоке
PHRASE_BONUS = 3.0      # множитель скора при смежной фразе

# --- панельный режим [12] ---
MAX_RUNS = 7            # потолок срезов одного вопроса
NOVELTY_STOP = 0.12     # новизна ниже этого — окрестность исчерпана
PANEL_PATIENCE = 2      # сколько прогонов подряд с низкой новизной до стопа
CORE_TOP = 12           # блоков ядра в панельном промпте
TAIL_TOP = 12           # блоков хвостов в панельном промпте

_QUESTION_WORDS = frozenset((
    "такое", "такой", "такая", "такие", "какой", "какая", "какое", "какие",
    "почему", "зачем", "когда", "где", "сколько", "можно", "нужно", "чем",
    "чего", "кто", "что", "есть", "был", "была", "быть", "каким", "как",
))
_STOP = frozenset((
    "и", "в", "не", "а", "на", "с", "по", "из", "для", "мы", "ты", "он",
    "она", "они", "это", "the", "же", "то", "бы", "ли", "у", "о", "об",
    "во", "ну", "да", "вот", "там", "тут", "уже", "ещё", "еще", "или",
    "либо", "но", "если", "мне", "мой", "моя", "нас", "вас", "про", "при",
    "все", "всё",
)) | _QUESTION_WORDS

SYSTEM = """Ты отвечаешь на вопрос пользователя, опираясь на блоки памяти из поля.

Блоки памяти — это предложения из архива диалогов, найденные по точкам десанта.
Они могут быть обрывочными и не связанными между собой. Правила:
1. Отвечай только на основе блоков. Не придумывай то, чего в них нет.
2. Если блоков мало для полного ответа — скажи прямо, чего не хватает.
3. Не пересказывай блоки целиком: собери из них связный ответ.
4. Если блоки (ВЕТВЬ 1, ВЕТВЬ 2, ...) ведут в разные стороны — не выбирай
   одну сам. Кратко перечисли, какие ветви видишь, и спроси, в какую копать.
"""

SYSTEM_PANEL = """Ты отвечаешь на вопрос пользователя, опираясь на блоки памяти из поля.

Это ПАНЕЛЬНЫЙ режим: память снята несколько раз, блоки показаны слоями.
- ЯДРО КОНСЕНСУСА — блоки, вернувшиеся в каждом срезе: самая прочная память.
- ВЗГЛЯДЫ — блоки, вернувшиеся лишь в части срезов: фуркационные хвосты,
  периферия взгляда. Это не ошибка — они дополняют ядро до объёма.

Правила:
1. Отвечай только на основе блоков. Не придумывай то, чего в них нет.
2. Ядро — основа ответа; взгляды используй как оттенки и дополнения.
3. Если блоков мало для полного ответа — скажи прямо, чего не хватает.
4. Если ядро и взгляды ведут в разные стороны — не выбирай одно сам:
   кратко перечисли, что видишь, и спроси, в какую сторону копать.
"""


def build_prompt(question: str, block: str) -> str:
    return (f"{SYSTEM}\n---\nПоле вернуло окрестность вокруг точки десанта."
            f"\n\n{block}\n---\nВопрос пользователя: {question}")


def build_panel_prompt(question: str, block: str) -> str:
    return (f"{SYSTEM_PANEL}\n---\nПамять снята панелью срезов."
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
    re.compile(r"^\|"),                    # маркдаун-таблицы
    re.compile(r"^[|`\-*_]{3,}\s*$"),      # разделители
)
_KEYVAL = re.compile(r"[\'\"]?\w+[\'\"]?\s*[:=]")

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


def _is_salad(s: str) -> bool:
    """Салат: длинная строка без единой пунктуации либо мешанина коротких
    слов. [10] порог коротких слов 0.55 при >= 10 слов — нормальные русские
    предложения («Мы не придумали...» = 0.44) больше не убиваются."""
    if len(s) > 100 and not any(ch in s for ch in ",.;:!?—"):
        return True
    ws = WORD_RE.findall(s.lower())
    if len(ws) >= 8:
        if sum(len(w) for w in ws) / len(ws) < 4.0:
            return True
        if len(ws) >= 10 and \
                sum(1 for w in ws if len(w) <= 2) > len(ws) * 0.55:
            return True
    return False


def _is_noise(text: str) -> bool:
    """Лог-мусор: даты, таймстампы, key=val, таблицы, салат."""
    s = " ".join(str(text).split())
    if not s:
        return True
    if len(_KEYVAL.findall(s)) >= 2:
        return True
    if sum(ch.isdigit() for ch in s) > len(s) * 0.4:
        return True
    if any(p.search(s) for p in _NOISE_PATTERNS):
        return True
    return _is_salad(s)


def _looks_like_code(text: str) -> bool:
    s = " ".join(str(text).split())
    return any(p.search(s) for p in _CODE_HINTS)


def _tag(text: str) -> str:
    """Код — память проекта: помечаем [code], не выбрасываем."""
    return "[code]" if _looks_like_code(text) else "[sentence]"


# ------------------------------------------------------------------ морфология

# Окончания: снятие (для стема) и генерация форм. Хвост — упорядочен по длине.
_ENDINGS = tuple(sorted({
    "иями", "ями", "ами", "ах", "ях", "ам", "ям", "ой", "ей", "ый", "ий",
    "ая", "яя", "ое", "ее", "ые", "ие", "ым", "им", "ом", "ем", "ую", "юю",
    "ого", "его", "ому", "ему", "ых", "их", "ов", "ев", "ешь", "ишь", "ет",
    "ит", "ут", "ют", "ат", "ят", "ла", "ло", "ли", "ся", "сь",
    "а", "я", "ы", "и", "у", "ю", "е", "о", "ь",
}, key=len, reverse=True))


def _stem(word: str) -> str:
    for suf in _ENDINGS:
        if word.endswith(suf) and len(word) - len(suf) >= 3:
            return word[: len(word) - len(suf)]
    return word


def _candidate_forms(stem: str) -> list:
    """Стем + все окончания (лёгкий стеммер: возможны ложные формы,
    их отсекает проверка существования в word_index)."""
    forms = [stem]
    for suf in _ENDINGS:
        f = stem + suf
        if len(f) >= 3:
            forms.append(f)
    return forms


def _ye_pairs(form: str) -> list:
    """Ё <-> Е: обе проверки, если буква есть."""
    out = [form]
    if "ё" in form:
        out.append(form.replace("ё", "е"))
    elif "е" in form:
        out.append(form.replace("е", "ё"))
    return out


def _expand_concept(cur, word: str) -> list:
    """Существующие формы одного концепта: [(term, df, weight), ...].
    Точная форма 1.0, сам стем 0.8, прочие формы 0.5."""
    stem = _stem(word)
    out, seen = [], set()
    for form in _candidate_forms(stem):
        for term in _ye_pairs(form):
            if term in seen:
                continue
            seen.add(term)
            df = cur.execute(
                "SELECT COUNT(*) FROM word_index WHERE word = ?",
                (term,)).fetchone()[0]
            if df == 0:
                continue
            if term == word:
                w = 1.0
            elif term == form == stem:
                w = 0.8
            else:
                w = 0.5
            out.append((term, df, w))
    return out


# ------------------------------------------------------------------ подключение

def _connect(db_path=DB_PATH):
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA query_only=ON")
    conn.execute("PRAGMA cache_size=-200000")   # ~200 МБ page cache
    return conn


def _extract_words(text: str) -> list:
    return [w for w in set(WORD_RE.findall(text.lower()))
            if len(w) >= MIN_WORD_LEN and w not in _STOP]


def _n_sentences(cur) -> int:
    return cur.execute(
        "SELECT COUNT(*) FROM modes WHERE role='sentence'").fetchone()[0]


def _norm_text(content: str) -> str:
    """Нормализованный текст: только слова, без пунктуации (фикс v2.2:
    регулярка выжигала слова вместо пунктуации — дедуп умирал)."""
    return " ".join(WORD_RE.findall(content.lower()))


# ---------------------------------------------------------------------- десант

def _desant(cur, query_words, n_docs, extra_words=(), deterministic=False):
    """
    Концепты (стемы) -> формы -> постинги -> скор.
    Скор формы: idf_eff x вес, где idf_eff = min(idf(формы), idf(точного))
    для сгенерированных форм; точная форма несёт полный свой IDF.
    -> покрытие по концептам -> фразовый бонус -> фильтр шума -> ветви.

    [11] deterministic=False (база): у слов с df > POSTINGS_CAP LIMIT
         отбирает случайный срез постингов — вариативный детерминизм,
         поле дышит. deterministic=True: LIMIT снят, все постинги —
         полный детерминизм, бит-в-бит воспроизводимость.
    Возвращает (hits, word_df, expansion).
    hits: [(hash, content, score, coverage, phrase), ...]
    """
    qwords = list(dict.fromkeys(list(query_words) + list(extra_words)))

    # 1) расширение: запросные слова -> концепты (стемы) с формами
    concepts, word_df, expansion, idf_caps = [], {}, {}, {}
    for w in qwords:
        if w in word_df:      # одно слово может дать тот же стем, что другое
            continue
        forms = _expand_concept(cur, w)
        if not forms:
            continue
        stem = _stem(w)
        concepts.append((stem, forms))
        df_exact = next((df for t, df, _ in forms if t == w), 0)
        word_df[w] = df_exact
        expansion[stem] = forms
        # [9] кап: IDF точного слова — потолок для всех его форм
        idf_caps[stem] = math.log(n_docs / df_exact) if df_exact else None

    postings = {}          # sentence_hash -> сумма idf_eff x вес
    hsets = {}             # стем -> объединённое множество постингов
    for stem, forms in concepts:
        cap = idf_caps[stem]
        hset = set()
        for term, df, weight in forms:
            idf = math.log(n_docs / df)
            if cap is not None and weight < 1.0:
                idf = min(idf, cap)      # [9] форма не дороже точного слова
            if deterministic:            # [11] полный детерминизм: без LIMIT
                cur.execute(
                    "SELECT sentence_hash FROM word_index WHERE word = ?",
                    (term,))
            else:
                cur.execute(
                    "SELECT sentence_hash FROM word_index WHERE word = ?"
                    " LIMIT ?", (term, POSTINGS_CAP))
            hs = {h for (h,) in cur.fetchall()}
            hset |= hs
            for h in hs:
                postings[h] = postings.get(h, 0.0) + idf * weight
        hsets[stem] = hset

    if not postings:
        return [], word_df, expansion

    top = sorted(postings.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_FETCH]
    hashes = [h for h, _ in top]

    # 2) покрытие по концептам (не по формам: форма != отдельный смысл)
    covered = {}
    for stem, hset in hsets.items():
        for h in hashes:
            if h in hset:
                covered[h] = covered.get(h, 0) + 1

    # 3) фразовый бонус: пересечение концептов + смежность форм в тексте
    phrase_hashes = set()
    phrase_pairs = []
    if len(concepts) >= 2:
        phrase_hashes = set.intersection(*hsets.values())
        for i in range(len(concepts)):
            for j in range(i + 1, len(concepts)):
                f1 = [t for t, _, _ in concepts[i][1]]
                f2 = [t for t, _, _ in concepts[j][1]]
                phrase_pairs.append((f1, f2))

    # 4) тексты кандидатов + нормализация для дедупа и фраз
    qs = ",".join("?" * len(hashes))
    cur.execute(f"SELECT hash, content FROM modes WHERE hash IN ({qs})", hashes)
    texts = dict(cur.fetchall())
    norm_texts = {h: _norm_text(t) for h, t in texts.items()}

    # 5) покрытие -> дедуп -> шум -> скор
    min_cov = MIN_COVERAGE if len(concepts) > 1 else 1
    hits, seen_text = [], set()
    for h, base in top:
        cov = covered.get(h, 0)
        if cov < min_cov:                 # одно совпадение — чаще случайность
            continue
        content = texts.get(h, "")
        ntext = norm_texts[h]
        if ntext in seen_text:            # дедуп: один текст — одна ветвь
            continue
        seen_text.add(ntext)
        if _is_noise(content):
            continue
        score, phrase = base, False
        if h in phrase_hashes:
            for f1, f2 in phrase_pairs:
                found = False
                for a in f1:
                    for b in f2:
                        if a + " " + b in ntext or b + " " + a in ntext:
                            found = True
                            break
                    if found:
                        break
                if found:
                    phrase = True
                    break
        if phrase:
            score = base * PHRASE_BONUS
        hits.append((h, content, score, cov, phrase))
    hits.sort(key=lambda r: (-r[2], r[0]))
    return hits, word_df, expansion


def _render_block(hits, word: str) -> str:
    """Блок ветвей: [ПОЛЕ] + ВЕТВЬ 1..N по PER_BRANCH предложений."""
    lines = ["[ПОЛЕ] точка десанта: «%s»" % word]
    for i, (h, content, _s, cov, phrase) in enumerate(hits):
        if i % PER_BRANCH == 0:
            lines.append("[ВЕТВЬ %d]" % (i // PER_BRANCH + 1))
        content = " ".join(content.split())
        ph = " [фраза]" if phrase else ""
        lines.append("  %s%s (совп. %d) %s"
                     % (_tag(content), ph, cov, content[:MAX_TEXT]))
    return "\n".join(lines)


# ------------------------------------------------------------------- контракт

def ask(question: str, db_path=DB_PATH, deterministic=False) -> dict:
    """Контракт voice/bridge: вопрос -> ветви -> промпт. Бэкенд — готовое поле.
    deterministic=True — полный детерминизм [11]: без LIMIT-срезов."""
    t0 = time.time()
    conn = _connect(db_path)
    cur = conn.cursor()
    n_docs = _n_sentences(cur)

    words = _extract_words(question)
    hits, word_df, expansion = _desant(cur, words, n_docs,
                                       deterministic=deterministic)

    r = {
        "question": question,
        "words": word_df,
        "expansion": expansion,
        "hits": hits,
        "word": None,
        "block": None,
        "prompt": None,
        "status": "не найдено",
        "deterministic": deterministic,
        "ms": int((time.time() - t0) * 1000),
        "params": {"branches": BRANCHES, "per_branch": PER_BRANCH,
                   "POSTINGS_CAP": POSTINGS_CAP, "TOP_FETCH": TOP_FETCH},
    }
    if not hits:
        conn.close()
        return r

    # якорь: самое редкое ОРИГИНАЛЬНОЕ слово запроса среди найденных
    # (не стем, не форма — фикс: якорь-стем «пол» был ошибкой v2.2-мока).
    # Если точных слов в индексе нет (df 0), а формы найдены — якорем
    # становится самая редкая найденная форма («гомеостаз» -> «гомеостазом»).
    found = [(df, w) for w, df in word_df.items() if df > 0]
    if not found:
        found = [(df, t) for forms in expansion.values()
                 for (t, df, _w) in forms]
    r["word"] = min(found)[1] if found else None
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
              db_path=DB_PATH, deterministic=False) -> dict:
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
    for h, content, _s, _c, _ph in prev["hits"]:
        for w in _extract_words(content):
            if w in seen_query or w in extra:
                continue
            df = cur.execute(
                "SELECT COUNT(*) FROM word_index WHERE word = ?",
                (w,)).fetchone()[0]
            if df and n_docs / df > 50:      # редкое: встречается реже 1 из 50
                extra.append(w)
                seen_query.add(w)
            if len(extra) >= quota:
                break
        if len(extra) >= quota:
            break

    hits, word_df, expansion = _desant(
        cur, list(prev.get("words") or {}), n_docs, extra_words=extra,
        deterministic=deterministic)
    conn.close()
    if not hits:
        return prev

    r = dict(prev)
    r["hits"] = hits
    r["words"] = dict(r.get("words") or {})
    r["words"].update(word_df)
    r["expansion"] = dict(r.get("expansion") or {})
    r["expansion"].update(expansion)
    r["block"] = _render_block(hits[:BRANCHES * PER_BRANCH],
                               prev.get("word") or "?")
    r["prompt"] = build_prompt(question, r["block"])
    r["status"] = "плацдарм·глубже"
    return r


# ------------------------------------------------------- панель [12]

def _hashes_of(r: dict) -> set:
    return {h for h, *_ in r["hits"]}


def _render_panel_block(panel: dict) -> str:
    """Блок панели: ЯДРО КОНСЕНСУСА + ВЗГЛЯДЫ (фуркационные хвосты)."""
    lines = ["[ПОЛЕ] панель: %d срезов, ядро %d, хвосты %d"
             % (panel["n_runs"], len(panel["core"]), len(panel["tails"]))]
    if panel["core"]:
        lines.append("[ЯДРО КОНСЕНСУСА]")
        for h, content, _score in panel["core"][:CORE_TOP]:
            content = " ".join(content.split())
            lines.append("  %s %s" % (_tag(content), content[:MAX_TEXT]))
    if panel["tails"]:
        lines.append("[ВЗГЛЯДЫ — фуркационные хвосты]")
        for h, content, cnt in panel["tails"][:TAIL_TOP]:
            content = " ".join(content.split())
            lines.append("  (%d/%d срезов) %s %s"
                         % (cnt, panel["n_runs"], _tag(content),
                            content[:MAX_TEXT]))
    return "\n".join(lines)


def panel_adaptive(question: str, db_path=DB_PATH,
                   max_runs=MAX_RUNS, novelty_stop=NOVELTY_STOP,
                   patience=PANEL_PATIENCE, deterministic=False,
                   ask_fn=ask) -> dict:
    """
    Адаптивная панель [12]: срезы подряд до насыщения окрестности.
    Новизна прогона = доля хешей, не бывших в предыдущих. Два прогона
    подряд с новизной ниже novelty_stop — стоп: воспоминание полное.
    ЯДРО — пересечение всех срезов; ХВОСТЫ — то, что в части срезов.
    В детерминистском режиме новизна второго прогона = 0, панель
    сворачивается после двух срезов — режимы согласованы.
    """
    t0 = time.time()
    slices, history, union = [], [], set()
    per_hash, best, content_of = {}, {}, {}
    low, saturated = 0, False

    for i in range(1, max_runs + 1):
        r = ask_fn(question, db_path, deterministic=deterministic)
        if not r["hits"]:
            break
        slices.append(r)
        hs = _hashes_of(r)
        new = hs - union
        union |= hs
        for h in hs:
            per_hash[h] = per_hash.get(h, 0) + 1
            sc = dict((x[0], x[2]) for x in r["hits"])[h]
            best[h] = max(best.get(h, 0.0), sc)
            content_of[h] = next(x[1] for x in r["hits"] if x[0] == h)
        novelty = len(new) / len(hs) if hs else 0.0
        history.append({"run": i, "hits": len(hs), "new": len(new),
                        "novelty": round(novelty, 3)})
        if novelty < novelty_stop:
            low += 1
            if low >= patience:
                saturated = True
                break
        else:
            low = 0

    n_runs = len(slices)
    core_list, tail_list = [], []
    if n_runs:
        core_hashes = {h for h, c in per_hash.items() if c == n_runs}
        core_list = [(h, content_of[h], best[h]) for h in core_hashes]
        core_list.sort(key=lambda x: (-x[2], x[0]))
        tail_hashes = {h for h, c in per_hash.items() if c < n_runs}
        tail_list = [(h, content_of[h], per_hash[h]) for h in tail_hashes]
        tail_list.sort(key=lambda x: (-x[2], -best[x[0]], x[0]))

    panel = {
        "question": question,
        "n_runs": n_runs,
        "saturated": saturated,
        "history": history,
        "core": core_list,
        "tails": tail_list,
        "union_size": len(union),
        "slices": slices,
    }
    if core_list or tail_list:
        panel["block"] = _render_panel_block(panel)
        panel["prompt"] = build_panel_prompt(question, panel["block"])
        panel["status"] = "панель"
    else:
        panel["block"] = None
        panel["prompt"] = None
        panel["status"] = "не найдено"
    panel["ms"] = int((time.time() - t0) * 1000)
    return panel


# --------------------------------------------------------------------- CLI

def _print_expansion(r):
    if not r.get("expansion"):
        return
    print("Расширение:")
    for stem, forms in r["expansion"].items():
        head = ", ".join("%s(df %d, w %.1f)" % (t, df, w)
                         for t, df, w in forms[:8])
        tail = "" if len(forms) <= 8 else " … +%d" % (len(forms) - 8)
        print('  стем «%s»: %s%s' % (stem, head, tail))


def main():
    # [13] --panel теперь принимает вопрос прямо после себя:
    #   --panel "вопрос"          --panel 5 "вопрос"
    #   --panel "вопрос" --deterministic
    # Классический --ask работает как раньше.
    args = sys.argv[1:]
    q = None
    if "--ask" in args:
        q = args[args.index("--ask") + 1]
    panel = "--panel" in args
    panel_max = None
    if panel:
        rest = args[args.index("--panel") + 1:]
        if rest and rest[0].isdigit():
            panel_max = int(rest[0])
            rest = rest[1:]
        if rest and not rest[0].startswith("--") and not q:
            q = rest[0]
    det = "--deterministic" in args

    if not q:
        print('Использование: python voice/field_bridge.py --ask "вопрос"'
              ' [--deterministic]')
        print('               python voice/field_bridge.py'
              ' --panel "вопрос" [N] [--deterministic]')
        return

    if panel:
        kwargs = {"deterministic": det}
        if panel_max:
            kwargs["max_runs"] = panel_max
        p = panel_adaptive(q, **kwargs)
        print("Статус: %s | %d мс | срезов: %d | насыщение: %s"
              % (p["status"], p["ms"], p["n_runs"],
                 "да" if p["saturated"] else "лимит"))
        print("История новизны: %s" % p["history"])
        print("Слов запроса (df): %s"
              % (p["slices"][0]["words"] if p["slices"] else {}))
        if p["slices"]:
            _print_expansion(p["slices"][0])
        if p["block"]:
            print("-" * 60)
            print(p["block"])
            print("-" * 60)
            print("ПРОМПТ (первые 1200 симв.):")
            print(p["prompt"][:1200])
        else:
            print("Поле не нашло точку десанта.")
    else:
        r = ask(q, deterministic=det)
        print("Статус: %s | %d мс%s"
              % (r["status"], r["ms"],
                 " | детерминизм" if det else ""))
        print("Слов запроса (df): %s" % r["words"])
        _print_expansion(r)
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
