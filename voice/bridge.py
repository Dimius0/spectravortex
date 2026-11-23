# voice/bridge.py — стык: вопрос → ветви-плацдармы → промпт для LLM.
# Поле не отвечает: отдаёт блоки памяти по ветвям. Семантику делает модель.
# Модель вправе уточнять: «в какую ветвь копать», «копай глубже 5», «стоп».
# Директивы парсит parse_directive(), повторный заход делает follow_up().
# Код в поле — не шум, а память проекта: помечается ролью [code].

import re

try:
    from voice.search import search_branches, _STOP, _norm
except ModuleNotFoundError:
    from search import search_branches, _STOP, _norm


SYSTEM = """Ты отвечаешь на вопрос пользователя, опираясь на блоки памяти из поля.

Блоки памяти — это фрагменты связей поля вокруг точек десанта. Они могут быть
обрывочными. Правила:
1. Отвечай только на основе блоков. Не придумывай то, чего в них нет.
2. Если блоков мало для полного ответа — скажи прямо, чего не хватает.
3. Не пересказывай блоки целиком: собери из них связный ответ.
4. Если блоков несколько (ВЕТВЬ 1, ВЕТВЬ 2, ...) и они ведут в разные стороны —
   не выбирай одну сам. Кратко перечисли, какие ветви видишь, и спроси,
   в какую копать.
"""

# ----------------------------------------------------------------------
# Шум против записи: лог-мусор фильтруем, код помечаем, а не выбрасываем.
# ----------------------------------------------------------------------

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
_WORD = re.compile(r"[а-яёa-z]{3,}")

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


def _words(text: str) -> set:
    return set(_WORD.findall(str(text).lower()))


def _is_noise(text: str) -> bool:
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


def _one_line(node, width: int = 120) -> str:
    return " ".join(str(_norm(node)[2]).split())[:width]


def _tag_of(node) -> str:
    """Роль узла для блока: sentence → sentence|code, остальное — ролью."""
    h, role, content = _norm(node)
    if role == "sentence":
        return "code" if _looks_like_code(content) else "sentence"
    return role


def _parents_of(graph, node) -> list:
    fn = getattr(graph, "parents", None)
    if not callable(fn):
        return []
    try:
        hs = fn(node)
    except Exception:
        return []
    out = []
    for h in hs:
        n = graph.get(h) if isinstance(h, str) else h
        if n is not None:
            out.append(n)
    return out


def _children_of(graph, node) -> list:
    fn = getattr(graph, "children", None)
    if not callable(fn):
        return []
    try:
        hs = fn(node)
    except Exception:
        return []
    out = []
    for h in hs:
        n = graph.get(h) if isinstance(h, str) else h
        if n is not None:
            out.append(n)
    return out


def expand_block(modes, graph,
                 max_extra: int = 8,
                 max_depth: int = 3,
                 min_gain: int = 2) -> list:
    """Адаптивная разведка вниз по связям: пока узлы приносят новые слова."""
    covered = set()
    for m in modes:
        covered |= _words(_norm(m)[2])
    seen = {_norm(m)[0] for m in modes}
    extra = []

    def _push(node):
        nonlocal covered
        h, role, content = _norm(node)
        if h in seen or _is_noise(content):
            return False
        gain = len(_words(content) - covered)
        if gain < min_gain:
            return False
        seen.add(h)
        covered |= _words(content)
        extra.append(node)
        return True

    frontier = list(modes)
    for _ in range(max_depth):
        next_frontier, added = [], 0
        for m in frontier:
            for child in _children_of(graph, m):
                if _norm(child)[0] in seen:
                    continue
                if _norm(child)[1] == "sentence":
                    if _push(child):
                        added += 1
                else:
                    next_frontier.append(child)
                if len(extra) >= max_extra:
                    return extra
        if added <= 1:
            break
        frontier = next_frontier
    return extra


def render_beachhead(branches, word: str, per_branch: int = 4) -> str:
    """Блоки ветвей: контекст + предложения. Детерминированный текст.
    Код не фильтруем — это память проекта; помечаем ролью [code]."""
    lines = [f"[ПОЛЕ] точка десанта: «{word}»"]
    for i, b in enumerate(branches, 1):
        ctx = b.get("context")
        if ctx is not None:
            lines.append(f"[ВЕТВЬ {i}] контекст: {_one_line(ctx, 100)}")
        else:
            lines.append(f"[ВЕТВЬ {i}]")
        for s in b["sentences"][:per_branch]:
            lines.append(f"  [{_tag_of(s)}] {_one_line(s)}")
    return "\n".join(lines)


def build_prompt(question: str, block: str) -> str:
    return (f"{SYSTEM}\n---\nПоле вернуло окрестность вокруг точки десанта."
            f"\n\n{block}\n---\nВопрос пользователя: {question}")


DEFAULTS = {"max_depth": 3, "max_extra": 8, "min_gain": 2,
            "max_branches": 3, "per_branch": 3}


def ask(question: str, graph, params: dict = None) -> dict:
    """Контракт: вопрос → ветви → промпт. params переопределяет DEFAULTS."""
    p = dict(DEFAULTS)
    p.update(params or {})

    branches = search_branches(question, graph,
                               max_branches=p["max_branches"],
                               per_branch=p["per_branch"])
    if not branches:
        return {"question": question, "branches": [], "extras": [],
                "block": None, "prompt": None, "status": "не найдено",
                "exact": False, "params": p}

    modes = [b["anchor"] for b in branches] + \
            [s for b in branches for s in b["sentences"]]
    extras = expand_block(modes, graph,
                          max_extra=p["max_extra"],
                          max_depth=p["max_depth"],
                          min_gain=p["min_gain"])

    meaningful = [w for w in question.lower().split() if w not in _STOP]
    word = meaningful[0] if meaningful else question.split()[0]

    block = render_beachhead(branches, word)
    if extras:
        lines = [block, "[ДОПОЛНИТЕЛЬНО]"]
        lines += [f"  [{_tag_of(x)}] {_one_line(x)}" for x in extras]
        block = "\n".join(lines)

    return {"question": question, "branches": branches, "extras": extras,
            "block": block, "status": "плацдарм", "exact": False,
            "prompt": build_prompt(question, block), "params": p}


# ----------------------------------------------------------------------
# Директивы модели: «ветвь 2», «глубже 5», «стоп»
# ----------------------------------------------------------------------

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
        d["max_depth"] = int(m.group(1)) if m.group(1) else DEFAULTS["max_depth"] + 2
    if _RE_STOP.search(text):
        d["stop"] = True
    return d


def follow_up(question: str, graph, prev: dict, directive: dict) -> dict:
    """Повторный заход по директиве. «Глубина» здесь — не спуск в листья,
    а чтение абзаца: сначала соседи предложений ветви по родителю,
    затем доп. разведка вниз. Внутри ветви порог мягче (min_gain=1)."""
    if directive.get("stop"):
        return prev
    p = dict(prev.get("params") or DEFAULTS)
    if directive.get("max_depth"):
        p["max_depth"] = directive["max_depth"]

    idx = directive.get("branch")
    if not idx or not (1 <= idx <= len(prev.get("branches") or [])):
        return prev  # ветвь не выбрана — блок без изменений

    b = prev["branches"][idx - 1]
    modes = [b["anchor"]] + b["sentences"]

    # 1) соседи: предложения того же абзаца-родителя
    siblings = []
    seen_s = {_norm(x)[0] for x in b["sentences"]}
    for s in list(b["sentences"]):
        for parent in _parents_of(graph, s):
            for child in _children_of(graph, parent):
                h, role, content = _norm(child)
                if role == "sentence" and h not in seen_s:
                    if not _is_noise(content):
                        seen_s.add(h)
                        siblings.append(child)

    extras = siblings[:max(4, p.get("max_extra", 8) // 2)]

    # 2) разведка вниз — добор, если есть
    down = expand_block(modes, graph,
                        max_extra=p.get("max_extra", 8),
                        max_depth=p.get("max_depth", 3),
                        min_gain=1)
    extra_seen = {_norm(x)[0] for x in extras}
    extras += [x for x in down if _norm(x)[0] not in extra_seen]

    word = prev.get("question", question).lower().split()[0]
    block = render_beachhead([b], word)
    if extras:
        lines = [block,
                 f"[ДОПОЛНИТЕЛЬНО · ветвь {idx}, глубина {p.get('max_depth', 3)}]"]
        lines += [f"  [{_tag_of(x)}] {_one_line(x)}" for x in extras]
        block = "\n".join(lines)

    return {"question": question, "branches": [b], "extras": extras,
            "block": block, "status": "плацдарм·ветвь", "exact": False,
            "prompt": build_prompt(question, block), "params": p}


if __name__ == "__main__":
    import time
    from pathlib import Path
    from voice.builder import build_field

    text = Path("JOURNAL.md").read_text(encoding="utf-8", errors="ignore")
    t0 = time.time()
    graph = build_field(text)
    print(f"построение поля: {time.time() - t0:.1f} сек")
    print("=" * 50)

    for q in ["что такое поле", "вихрь", "TEES"]:
        r = ask(q, graph)
        print("Вопрос:", r["question"], f"({r['status']})")
        if r["block"] is None:
            print("  поле не нашло точку десанта")
        else:
            print(r["block"])
            print("-" * 50)
            print("ПРОМПТ:")
            print(r["prompt"])
        print("=" * 50)

    # демо директивы: модель сказала «ветвь 2, копай глубже 5»
    r = ask("вихрь", graph)
    if r["branches"]:
        d = parse_directive("ветвь 2, копай глубже 5")
        print("Директива модели:", d)
        r2 = follow_up("вихрь", graph, r, d)
        print(r2["block"])
