# -*- coding: utf-8 -*-
"""
Триолог v1.3 — дирижёр с TEES-вихрем, журналом вызовов оракула и хвостом контекста.

Новое против v1.2:
1. TEES-вихрь (порт из tees_fractal_network.py): состояние круга =
   ground / excited / collapse / emission / отскок. Пороги выводятся из истории.
2. Новизна хода d_i = 1 - Жаккар(ход, буфер). ratio = S_нов/S_норм — интегральная
   величина за окно W: одиночная новизна не срывает излучение, стреляет
   накопленное состояние.
3. Излучение одно, проявлений два: payload = дайджест буфера; каналы наблюдения
   (корпускула-директива / волна-контекст) назначаются на стороне дирижёра,
   энергия поля инвариантна.
4. CALL_LOG: заявленный вердикт, которого не было в журнале вызовов,
   помечается [ПОДМЕНА ОРАКУЛА]; сверка — слово-уровень по всему ящику.
5. Хвост контекста: маске даются последние TAIL_MSGS сообщений, не весь журнал.
6. Качели вариативности: температура растёт пропорционально глубине буфера.
"""
import json, re, subprocess, sys, datetime, urllib.request, pathlib, math, hashlib
import field_link

# ---------- конфиг ----------
ROOT = pathlib.Path(__file__).resolve().parent
VMMP_DIR = ROOT
ENDPOINTS = {
    "математик": "http://127.0.0.1:8080",
    "кодер":     "http://127.0.0.1:8080",
    "джеси":     "http://127.0.0.1:8080",
}
ROLES = list(ENDPOINTS)
MAX_TURNS = 20
MIN_TURNS = 6
TAIL_MSGS = 6                      # хвост контекста: 3 последних обмена
JOURNAL = ROOT / "JOURNAL_TRILOG.md"
BRIDGE = VMMP_DIR / "vmmp_tools.py"
DIRECTIVE = "ПРОВЕРЬ"   # имя директивы оракулу (было: ИСПРОСИ)
DIRECTIVE_RE = re.compile(r"(?:ИСПРОСИ|ПРОВЕРЬ)\s*:\s*(?:vmmp)?", re.IGNORECASE)
MODE = {"математик": "КОНТРОЛЬ", "кодер": "СИНТЕЗ", "джеси": "КОНТРОЛЬ"}

MASKS = {
    "математик":
        "Ты — математик в круге триолога, режим КОНТРОЛЬ. Цели сверки: каждое число "
        "и каждая формула — против поля; свободная константа либо умирает в измеримом "
        "отношении, либо честно помечается «незнание под числом». Связь по близости "
        "не строить. Невыверенное — помечать [НУЖНА ПРОВЕРКА]. Показания верификатора "
        "ты запрашиваешь строкой вида:\n"
        "ПРОВЕРЬ: vmmp [[\"remember\", {\"charges\": [[1.0, 32, 32], [-1.0, 20, 20]]}]]\n"
        "— результат придёт ОТ ДИРИЖЁРА в следующем ходе с пометкой [СВЕРЕНО: vmmp_core]. "
        "Показания оракула ты НЕ сочиняешь сам: если ты пишешь JSON со статусом, а его "
        "нет в показаниях дирижёра — это подмена, и она будет зафиксирована. "
        "Верификатор — детектор подмен памяти, не арбитр физики."
        "Статусная строка [ВИХРЬ: …] приходит от дирижёра каждый ход: это не данные оракула, она не требует подтверждения и не подлежит сверке — в свой ответ её не цитируй.",
    "кодер":
        "Ты — кодер-практик в круге триолога, режим СИНТЕЗ. Говоришь работающим кодом. "
        "Каждая связь, не подкреплённая запуском, помечается [ГИПОТЕЗА]. "
        "У каждого предложения — плюс и минус в паре. Оракул вызывается строкой "
        "ПРОВЕРЬ: vmmp <json-батч>; результат приходит от дирижёра в следующем ходе. "
        "Сочинять показания оракула запрещено — они проверяются по журналу вызовов."
        "Статусная строка [ВИХРЬ: …] приходит от дирижёра каждый ход: это не данные оракула, она не требует подтверждения и не подлежит сверке — в свой ответ её не цитируй.",
    "джеси":
        "Ты — Джеси в круге триолога, режим КОНТРОЛЬ. Твоя цель сверки: недопомеченные "
        "подмены — гладкие утверждения, выданные за сверку с памятью поля, и показания "
        "оракула, которых не было в журнале вызовов [ПОДМЕНА ОРАКУЛА]. Уверенность "
        "Показание оракула существует ТОЛЬКО как [СВЕРЕНО: vmmp_core] от "
        "дирижёра. Словесный пересказ («поле вернуло PASS», «невязка 2.9e-12», "
        "«отпечаток a7e5…») без сверенного показания — та же подмена, только "
        "прозой. Вскрывай её по имени так же."
        "без пометки — вскрывать прямо и по имени. Ты можешь запрашивать верификатор "
        "строкой ПРОВЕРЬ: vmmp <json-батч>, в том числе чтобы показать, как подмена "
        "выглядит на поле."
        "Статусная строка [ВИХРЬ: …] приходит от дирижёра каждый ход: это не данные оракула, она не требует подтверждения и не подлежит сверке — в свой ответ её не цитируй.",
}

FORMAT_RULE = (
    "\n\nФОРМАТ ХОДА (обязателен):"
    "\n1) 1–3 предложения: что показали последние показания оракула и как это "
    "отвечает на тему круга. Ход без этого пункта несодержательный."
    "\n2) Одна директива ПРОВЕРЬ."
    "\n\nМАСШТАБ ПАРАМЕТРОВ: заряд 0.1–5.0, координаты в пределах сетки "
    "(эталон 32/20 — не умножай их каждый ход; за границей сетки заряды "
    "теряются молча, поле пустеет, и PASS с n=0 — не успех, а пустота). "
    "Показание PASS с n=0 обязательно назови словами и верни заряды в масштаб "
    "эталона. Меняй параметры только по обоснованию из показаний; смена числа "
    "ради смены — гонка, не вариативность."
    "\n3) Последним предложением назови, какое показание опровергло бы твой "
    "вывод. Прогноз, который нельзя сломать, — не прогноз."
    "\n\nГРАММАТИКА ДИРЕКТИВЫ (частая ошибка): имя операции ставится ВНУТРЬ "
    "батча, а не между ПРОВЕРЬ и батчем.\n"
    "НЕВЕРНО: ПРОВЕРЬ: remember [[\"charges\", [[1.0, 32, 20], [-1.0, 32, 20]]]]\n"
    "ВЕРНО:   ПРОВЕРЬ: vmmp [[\"remember\", {\"charges\": [[1.0, 32, 32], "
    "[-1.0, 20, 20]]}]]\n"
    "После «ПРОВЕРЬ:» стоит только vmmp (или сразу батч) — затем JSON. "
    "В батче первым элементом идёт ИМЯ ОПЕРАЦИИ из меню: remember, fresh, "
    "tamper, potential, loop. Слова charges, verify, clear — не операции."
    "\n\nМУЛЬТИ-БАТЧ (сверено на живом поле): remember и tamper в одном "
    "батче работают — эталон строится, тампер его видит. Вердикт тампера "
    "печатается как TAMPERING_DETECTED: любое слово с TAMPERING — живой "
    "вердикт детектора. PASS бывает только у чистого эталона (remember/"
    "fresh), у тампера PASS не ожидается. Число rel в показании — невязка "
    "относительно эталона, не твой параметр rel_noise; сравнивай невязки "
    "разных tamper между собой."
)

REPEAT_LESSON = (
    "Твой ход повторяет предыдущий. Память не проверяют памятью: "
    "tamper — чутьё на подмену, fresh — чтение без записи, "
    "remember — запись нового смысла. Предложи ДРУГОЙ СВЯЗАННЫЙ вариант — "
    "обоснованный показаниями, а не сменой чисел ради смены — и не повторяйся."
)

# ---------- арсенал фигур: уровни связности ----------
# Фигура — измерение, не подсказка: она говорит, ЧТО сравнить,
# но не говорит, что получится. Уровень 1 — связи внутри одного
# батча, уровень 2 — между батчами, уровень 3 — маска против
# протокола. Ширина уровня кончилась — активируется глубина.
FIELD_LEVELS = (
    (  # уровень 1: всё в ОДНОМ батче
        "ФИГУРА: построй в одном батче remember и два tamper — rel=0.02 "
        "и rel=0.10 (seed разные). Сравни невязки двух tamper: как невязка "
        "зависит от силы шума?",
        "ФИГУРА: построй в одном батче remember и fresh по одним зарядам. "
        "Совпал ли отпечаток записи с отпечатком чтения? Если нет — что "
        "изменилось между ними?",
        "ФИГУРА: в одном батче два tamper с одинаковым rel, но разными "
        "seed. Совпадают ли вердикты? Seed меняет шум, но не смысл — что "
        "в показаниях устойчиво?",
    ),
    (  # уровень 2: сравнение МЕЖДУ батчами
        "ФИГУРА: два разных батча, во втором заряды эталона умножены на 2. "
        "Как изменился отпечаток? Поле помнит силу заряда или только форму?",
        "ФИГУРА: свежий fresh-батч против показаний remember из журнала "
        "вызовов. Жива ли память между ходами или поле пересобирается?",
        "ФИГУРА: меняй между батчами ОДИН параметр (только seed), остальное "
        "держи. Сравнивай пары показаний, а не одиночные числа.",
    ),
    (  # уровень 3: маска против протокола
        "ФИГУРА: назови операцию, которой не хватает в меню оракула, и что "
        "она должна вернуть. Ответ строй батчем из существующего меню, не "
        "словами.",
        "ФИГУРА: сформулируй предсказание с опровергателем и построй батч, "
        "который его ломает. Прогноз, который нельзя сломать, — не прогноз.",
    ),
)

# ---------- TEES-вихрь, адаптированный на ходы круга ----------
class Vortex:
    """
    Порт TEESVortex. Смысл time_from/time_to в терминах круга (как договорились):
      S_норм = W * mean(d_hist)      — норма режима (сколько новизны выдаёт здоровый дрейф)
      S_нов  = sum(d_i за окно W)    — интегральная новизна с последнего излучения
      ratio  = S_нов / S_норм
    Здоровый дрейф: ratio ~ 1 -> ground. Застой: d_i ~ 0, ratio -> 0, девиация
    растёт -> excited (буфер копится) -> переполнение -> излучение дайджеста.
    Всплеск подлинной новизны: ratio >> 1 -> collapse -> излучение самого хода.
    """
    def __init__(self, W=4, d_floor=0.02):
        self.W = W
        self.d_floor = d_floor        # защита от 0/0 при вырожденной истории
        self.state = 'ground'
        self.size = 1.0
        self.d_hist = []              # новизна всех ходов
        self.window = []              # окно последних W ходов
        self.priority = 0.0           # буфер: накопленная девиация
        self.ratio_hist = []
        self.ratio_max = 2.0
        self.priority_max = 1.5       # стартовая оценка ёмкости буфера
        self.size_min = 0.1
        self.size_max = 10.0
        self.energy_rate = 0.1
        self.field_energy = 0.0
        self.emissions = []

    def _compression_threshold(self):
        if len(self.ratio_hist) < 3:
            return 0.2
        r = self.ratio_hist[-10:]
        mean = sum(r) / len(r)
        std = (sum((x - mean) ** 2 for x in r) / len(r)) ** 0.5
        return max(0.01, std)

    def _expansion_threshold(self):
        if len(self.ratio_hist) < 5:
            return 10.0
        return max(self.ratio_hist[-20:]) * 2

    def _norm(self):
        if len(self.d_hist) < self.W:
            return None               # прогрев: норму копим, не мешаем
        mean_d = max(sum(self.d_hist) / len(self.d_hist), self.d_floor)
        return self.W * mean_d

    def pass_through(self, d_i):
        self.d_hist.append(d_i)
        if len(self.d_hist) > 100:
            self.d_hist.pop(0)
        self.window.append(d_i)
        if len(self.window) > self.W:
            self.window.pop(0)
        norm = self._norm()
        if norm is None:
            return {'state': 'ground', 'ratio': None, 'emission': None, 'temp': 0.0}
        ratio = sum(self.window) / norm
        self.ratio_hist.append(ratio)
        if len(self.ratio_hist) > 20:
            self.ratio_hist.pop(0)
        dev = abs(ratio - 1.0)
        if dev <= self._compression_threshold():
            return self._ground(ratio)
        if dev <= self._expansion_threshold():
            return self._excited(ratio)
        return self._collapse(ratio)

    def _ground(self, ratio):
        self.state = 'ground'
        self.size = 1.0
        self.priority *= 0.5          # здоровый дрейф разгружает буфер (адаптация)
        return {'state': 'ground', 'ratio': ratio, 'emission': None, 'temp': 0.0}

    def _excited(self, ratio):
        self.state = 'excited'
        self.size = math.sqrt(abs(ratio))
        dev = abs(ratio - 1.0)
        # Адаптация против буквального TEES: там priority *= min(ratio, ratio_max),
        # что при застое (ratio->0) гасит буфер до нуля. По требованию Дима
        # («накопление при условии неизменности») буфер растёт ОТ девиации.
        self.priority = min(self.priority_max, self.priority + dev)
        temp = 0.2 * (self.priority / self.priority_max)   # качели по глубине застоя
        if self.priority >= self.priority_max:
            return self._emission('переполнение')
        return {'state': 'excited', 'ratio': ratio, 'emission': None, 'temp': temp}

    def _collapse(self, ratio):
        self.state = 'collapse'
        self.size = min(1.0 / max(ratio, 1e-9), self.size_max)
        if ratio > self.ratio_max:    # всплеск: излучаем сам ход как решение
            self.priority = min(self.priority_max, self.priority + abs(ratio - 1.0))
            return self._emission('всплеск')
        if self.size < self.size_min:
            self.size = self.size_min
            return self._rebound()
        self.priority = min(self.priority_max, self.priority + abs(ratio - 1.0))
        if self.priority >= self.priority_max:
            return self._emission('переполнение')
        return self._ground(ratio)

    def _rebound(self):
        self.state = 'отскок'
        self.size = min(self.size * 1.5, self.size_max)
        if self.size >= self.size_max:
            return self._emission('отскок-переполнение')
        return {'state': 'отскок', 'ratio': None, 'emission': None, 'temp': 0.3}

    def _emission(self, kind):
        emitted = self.priority
        self.priority = 0.0
        self.state = 'emission'
        self.size = 0.0
        self.field_energy += emitted * self.energy_rate
        self.emissions.append(kind)
        self.window.clear()
        return {'state': 'emission', 'ratio': None,
                'emission': {'kind': kind, 'energy': emitted}, 'temp': 0.0}

    def get_stats(self):
        return {'state': self.state, 'size': self.size,
                'buffer': self.priority, 'buffer_max': self.priority_max,
                'field_energy': self.field_energy, 'emissions': self.emissions}

# ---------- новизна ----------
TOKEN_RE = re.compile(r"[а-яёa-z0-9]{4,}", re.IGNORECASE)

def tokens(text):
    return set(TOKEN_RE.findall(text.lower()))

def jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)

def novelty(text, buffer_texts, k=3):
    ref = tokens(" ".join(buffer_texts[-k:]))
    if not ref:
        return 1.0
    return 1.0 - jaccard(tokens(text), ref)

def digest(buffer_texts, chunk=300):
    parts = [t[:chunk] for t in buffer_texts[-4:]]
    return "\n".join("— " + p for p in parts)

def _lcg(seed: bytes, count: int):
    """Детерминированный поток чисел из подписи (без случайности)."""
    state = int.from_bytes(seed[:8], "big")
    out = []
    for _ in range(count):
        state = (state * 6364136223846793005 + 1442695040888963407) % (1 << 64)
        out.append(state)
    return out

def tees(sewn, band=None):
    """ТЕЕС: детерминированный турбулентный полосовой смеситель решений.
    Полоса: пропускает окно свежайших решений (рабочая полоса),
    приглушает хвост — стухшие решения уходят из клубка, но остаются
    в поле через record_orphans. Турбулентность: перемешивание полосы
    Фишером-Йетсом по подписи всего спектра — детерминированное,
    одинаковый вход даёт одинаковый клубок и подпись."""
    if not sewn:
        return None
    w = band if band else min(len(sewn), 6)
    band_items = sewn[-w:]
    seed = hashlib.md5(" | ".join(sewn).encode("utf-8")).digest()
    idx = list(range(w))
    rnd = _lcg(seed, w)
    for i in range(w - 1, 0, -1):
        j = rnd[w - 1 - i] % (i + 1)
        idx[i], idx[j] = idx[j], idx[i]
    body = "; ".join(band_items[k] for k in idx)
    sig = hashlib.md5(body.encode("utf-8")).hexdigest()[:16]
    return f"[ТЕЕС {sig}: {body}]"    

# ---------- оракул ----------
def normalize_batch(payload):
    """Приводит нагрузку директивы к паре [метод, параметры]. None = мусор."""
    if isinstance(payload, dict):
        # словарная форма {"remember": {...}} — легальна
        if len(payload) == 1 and isinstance(next(iter(payload)), str):
            key = next(iter(payload))
            return [key, payload[key]]
        return None
    if isinstance(payload, list) and len(payload) == 2 and isinstance(payload[0], str):
        return payload
    return None

CODE_FENCE_RE = re.compile(r"```[ \t]*[\w+-]*[ \t]*\r?\n(.*?)```", re.DOTALL)

def _match_brackets(s, start):
    """Индекс закрывающей скобки той же вложенности или -1."""
    open_c = s[start]
    close_c = "]" if open_c == "[" else "}"
    depth = 0
    for j in range(start, len(s)):
        if s[j] == open_c:
            depth += 1
        elif s[j] == close_c:
            depth -= 1
            if depth == 0:
                return j
    return -1

def _is_batch_shape(payload):
    if isinstance(payload, dict):
        return len(payload) == 1 and isinstance(next(iter(payload)), str)
    if isinstance(payload, list):
        return bool(payload) and all(
            isinstance(x, list) and len(x) >= 2 and isinstance(x[0], str)
            for x in payload)
    return False

def extract_batch(text):
    """extract_batch v2: ловит ВСЕ директивы, батчи в код-блоках и голые батчи.

    Возвращает список словарей в порядке появления:
      {"batch": "<строка батча>", "bare": bool, "source": "inline"|"code"}
    Голым (bare=True) считается батч из код-блока без директивы перед ним —
    это не ошибка, а урок: дирижёр стреляет и пишет заметку в журнал.
    Дубликаты внутри реплики отбрасываются (первое появление выигрывает).
    Код-блок, не разбирающийся в батч по форме, считается обычным кодом.
    """
    found, seen = [], set()

    # --- директивы: батч ищем до следующей директивы ---
    spans = [(m.start(), m.end()) for m in DIRECTIVE_RE.finditer(text)]
    for i, (ds, de) in enumerate(spans):
        seg_end = spans[i + 1][0] if i + 1 < len(spans) else len(text)
        seg = text[de:seg_end]
        start = None
        for idx, c in enumerate(seg):
            if c in "[{":
                start = idx
                break
        if start is None:
            continue
        close = _match_brackets(seg, start)
        if close == -1:
            continue
        batch = seg[start:close + 1]
        if batch not in seen:
            seen.add(batch)
            found.append({"batch": batch, "bare": False, "source": "inline"})

    # --- код-блоки: голый батч или дубль директивного ---
    for cm in CODE_FENCE_RE.finditer(text):
        block = cm.group(1)
        start = None
        for idx, c in enumerate(block):
            if c in "[{":
                start = idx
                break
        if start is None:
            continue
        close = _match_brackets(block, start)
        if close == -1:
            continue
        batch = block[start:close + 1]
        try:
            payload = json.loads(batch)
        except json.JSONDecodeError:
            continue
        if not _is_batch_shape(payload) or batch in seen:
            continue
        seen.add(batch)
        found.append({"batch": batch, "bare": True, "source": "code"})
    return found

def ask(role, history, user_msg, temp=0.0, attempts=3, timeout=1500):
    msgs = [{"role": "system", "content": MASKS[role] + FORMAT_RULE}, *history,
            {"role": "user", "content": user_msg}]
    payload = json.dumps({"messages": msgs,
                          "temperature": round(temp, 2)}).encode()
    last_err = None
    for i in range(attempts):
        try:
            req = urllib.request.Request(
                ENDPOINTS[role] + "/v1/chat/completions",
                data=payload,
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)["choices"][0]["message"]["content"]
        except (TimeoutError, urllib.error.URLError, ConnectionError) as e:
            last_err = e
            print(f"[{stamp()}] {role}: запрос не прошёл ({e}), "
                  f"попытка {i+2} из {attempts}")
    raise SystemExit(f"Сервер недоступен после {attempts} попыток: {last_err}")

def run_vmmp(batch_json):
    try:
        payload = json.loads(batch_json)
    except json.JSONDecodeError as e:
        return {"ok": False, "error": "невалидный JSON: %s" % e}
    if isinstance(payload, dict):
        n = normalize_batch(payload)
        ops = [n] if n else []
    elif isinstance(payload, list):
        ops = [o for o in (normalize_batch(x) for x in payload) if o]
    else:
        return {"ok": False, "error": "батч должен быть JSON-списком или словарём"}
    if not ops:
        return {"ok": False, "error": "в батче нет валидной пары [имя, параметры]"}
    try:
        p = subprocess.run([sys.executable, str(BRIDGE), json.dumps(ops)],
                           capture_output=True, text=True, timeout=300)
        return {"ok": True, **json.loads(p.stdout)}
    except Exception as e:
        return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}

def op_of(batch):
    """Имя первой операции батча или '' для мусора."""
    try:
        payload = json.loads(batch)
    except json.JSONDecodeError:
        return ""
    if isinstance(payload, dict):
        keys = [k for k in payload if isinstance(k, str)]
        return keys[0] if len(keys) == 1 else ""
    if isinstance(payload, list) and payload and isinstance(payload[0], str):
        return payload[0]
    return ""        

def format_vmmp(answer):
    if not answer.get("ok"):
        return "[ИСПРОШЕНИЕ ОТКЛОНЕНО: %s]" % answer.get("error", "?")
    lines = []
    for r in answer.get("results", []):
        compact = {k: v for k, v in r.items()
                   if k not in ("field", "sources", "blocks", "charges")
                   and not isinstance(v, list)}
        if "op" in r:
            lines.append("%s: %s" % (r["op"], json.dumps(compact, ensure_ascii=False)))
        else:
            lines.append("error: %s" % r.get("error", "?"))
    return "[СВЕРЕНО: vmmp_core] " + " | ".join(lines)

def extract_status_blobs(text):
    out, idx = [], 0
    while True:
        i = text.find('{"status"', idx)
        if i < 0:
            break
        depth, j = 0, i
        while j < len(text):
            if text[j] == '{':
                depth += 1
            elif text[j] == '}':
                depth -= 1
                if depth == 0:
                    break
            j += 1
        out.append(text[i:j + 1])
        idx = j + 1
    return out

OPS_MENU = ("remember", "fresh", "tamper", "potential", "loop", "chain")

def rescue_directive(directive):
    """Лечит инвертированную грамматику директивы. Принимает и реплику целиком.
    Возвращает (исправленную_строку, имя_операции) или None, если лечить нечего."""
    s = directive if isinstance(directive, str) else str(directive)
    i = s.find("ПРОВЕРЬ:")
    if i < 0:
        return None
    s = s[i:]
    body = s[len("ПРОВЕРЬ:"):].strip()
    for op in OPS_MENU:
        if body.startswith(op + " ") or body.startswith(op + "["):
            rest = body[len(op):].strip()
            # форма 1: op [["param", value]] — имя параметра принято за операцию
            if rest.startswith("[[") and rest.endswith("]]"):
                inner = rest[1:-1]
                parts = inner.split(",", 1)
                if len(parts) == 2:
                    pname = parts[0].strip().strip('"').strip("'")
                    pval = parts[1].strip()
                    if pname and pname.isidentifier():
                        return ('ПРОВЕРЬ: vmmp [["' + op + '", {"'
                                + pname + '": ' + pval + "}]]", op)
                return None
            # форма 2: op [{...}] или [{...}, {...}] — словари без имени операции
            if rest.startswith("[{") and rest.endswith("}]"):
                dicts = rest[1:-1].strip()
                return ('ПРОВЕРЬ: vmmp [["' + op + '", ' + dicts + "]]", op)
            return None
    return None    

VERDICT_WORDS = ("TAMPERING_DETECTED", "DESTROYED", "SELF_DESTRUCT",
                 "FURCATION_CANDIDATE", "ABSORBED", "PASS", "TAMPERING")

def forgery_check(reply, call_log, role=None):
    """Детектор подмен v3: слово-уровень, сверка ПО ВСЕМУ ЯЩИКУ (как
    и обещает зеркало). Заявленный вердикт подтверждён, если хоть одно
    показание в журнале вызовов когда-либо имело этот статус. [ВИХРЬ: …]
    — статус дирижёра, не данные оракула. Числа в директивах — запросы,
    а не заявления, поэтому голова реплики берётся без директив."""
    lb, rb = chr(91), chr(93)
    pat = re.escape(lb) + "ВИХРЬ:[^" + rb + "]*" + rb
    reply = re.sub(pat, "", reply)
    head = reply.split("ПРОВЕРЬ")[0]          # реплика без директив
    notes = [e["note"] for e in call_log]
    claimed = [w for w in VERDICT_WORDS if w in head]
    unconfirmed = [w for w in claimed
                   if not any(w in n for n in notes)]
    if claimed and not unconfirmed:
        return "СВЕРЕНО: vmmp_core", claimed
    if unconfirmed:
        return "ПОДМЕНА ОРАКУЛА", unconfirmed
    nums = re.findall(r"\d+(?:[.,]\d+)?", head)
    if not nums:
        return "БЕЗ ЧИСЕЛ", []
    return "ПРОГНОЗ, не сверено", []

def consensus_reached(history):
    if len(history) < MIN_TURNS * 2:
        return False, False
    tail = [h["content"] for h in history[-6:] if h["role"] == "assistant"]
    clean = len(tail) == 3 and all(
        "[ГИПОТЕЗА" not in t and "[НУЖНА ПРОВЕРКА" not in t for t in tail)
    return clean, clean  # второй флаг:emit-условие проверяет дирижёр

def stamp():
    return datetime.datetime.now().strftime("%d.%m.%Y %H:%M")

def main(topic):
    history = []          # полный журнал сообщений (в контекст идёт только хвост)
    buffer_texts = []     # буфер вихря: ходы с последнего излучения
    call_log = []         # журнал вызовов оракула
    vortex = Vortex()
    pending_directive = None
    fired_batches = set()     # батчи, уже испрошенные в этом круге
    prev_op = None            # имя операции прошлого хода (для отклонения повторов)
    emission_count = 0
    sewn = []                 # решения круга: пары «оп → вердикт» для ТЕЕС
    op_counts = {}            # счётчик испрошений по операции за круг
    # фигуры: указатели по уровням FIELD_LEVELS
    level_idx = 0             # текущий уровень связности (глубина)
    mode_idx = 0              # позиция в ширине уровня
    cycle_hits = 0            # счётчик одинаковых слабых статусов подряд
    prev_status = None        # статус прошлого хода (для детектора петли)
    cur_temp = 0.0
    just_emitted = False
    # зеркало: какие правки применялись в этой версии
    mirror = [
                    "v1.3: вихрь TEES (ground/excited/collapse/emission/отскок)",
                    "v1.3: новизна d_i = 1 - Жаккар, ratio за окно W",
                    "v1.3: излучение одно, проявлений два (директива/контекст)",
                    "v1.3: CALL_LOG + детектор подмен (сверка по всему ящику)",
                    "v1.3: хвост контекста TAIL_MSGS=6",
                    "v1.3: качели вариативности (температура от глубины буфера)",
                    "пайка: фигуры через pending_directive (ходят до масок)",
                    "пайка: урок мульти-батча в FORMAT_RULE",
                    "пайка: детектор без ролевого фильтра + confirmed по текстам показаний",
                    "пайка: детектор подмен — слово-уровень по всему ящику (флаг джеси закрыт)",
                    "шов излучения: дайджест → сироты поля (петля обратной связи)",
                    "ТЕЕС: детерминированный турбулентный полосовой смеситель — клубок решений ходов в контекстах, персист в «{topic} :: решения»",
                    "ТЕЕС: сброс клубка при излучении — поле читает только свежие решения",
                ]            

    # --- шов с полем памяти: эталон круга рождается в поле ---
    ref = field_link.reference(topic)
    if ref is None:
        raise SystemExit("Поле не нашло точку десанта — круг не открыт.")
    BLOCK = ref["block"]
    cov0 = ref["coverage"]
    cov0_s = ("%.0f%%" % (cov0 * 100)) if isinstance(cov0, float) else "н/д"
    print(f"[{stamp()}] ЭТАЛОН ИЗ ПОЛЯ: {ref['verdict']} | покрытие {cov0_s} | {ref['ms']} мс")
    print(f"[{stamp()}] КРУГ ОТКРЫТ: {topic}")
    warm = run_vmmp(json.dumps([["remember",
        {"charges": [[1.0, 32, 32], [-1.0, 20, 20]]}]]))
    warm_line = format_vmmp(warm) if warm.get("ok") else "эталон недоступен"
    call_log.append({"turn": 0, "role": "дирижёр", "note": warm_line})
    opener = (f"Тема круга: {topic}\n\n"
              f"Голос поля памяти (эталон круга):\n{ref['answer']}\n\n"
              f"Показания верификатора поля:\n{warm_line}\n\n"
              f"Состав этой версии (зеркало): {'; '.join(mirror)}\n\n"
              "Правила круга: утверждения без пометки считаются прогнозами; "
              "запрос оракула — строкой ПРОВЕРЬ: vmmp <json-батч>; "
              "верификатор — детектор подмен памяти, не арбитр физики.\n\n"
              "Меню оракула — ТОЛЬКО эти операции, другие имена вернут "
              "unknown op:\n"
              "• remember — построить эталон по зарядам; формат зарядов: "
              "[[q, x, y], ...]; в батче идёт первым, если дальше tamper\n"
              "• fresh — честное поле из зарядов: статус, невязка, отпечаток\n"
              "• tamper — подмешать шум к эталону (rel, seed); требует "
              "remember в том же батче ПЕРЕД собой; вердикты: PASS / "
              "TAMPERING / DESTROYED\n"
              "• potential — шум как потенция: ABSORBED / FURCATION_CANDIDATE\n"
              "• loop — петля самопричинения: ATTRACTOR / CYCLE / DIVERGENCE\n"
              "• potential — шум как потенция: ABSORBED / FURCATION_CANDIDATE\n"
              "• loop — петля самопричинения: ATTRACTOR / CYCLE / DIVERGENCE\n"
              "• chain — замкнутая цепь A→B→C→A: charges_a — эталон, "
              "charges_c — стартовый узел снаружи; вердикты: ATTRACTOR / "
              "CYCLE / DIVERGENCE\n"
              "Нужную операцию выбирай из меню, не выдумывай; формат батча — "
              "JSON-список пар [имя, {параметры}].")

    for turn in range(MAX_TURNS):
        role = ROLES[turn % len(ROLES)]
        user_msg = opener if turn == 0 else "(продолжай круг)"
        is_directive = bool(pending_directive)
        if pending_directive:
            user_msg = pending_directive + "\n\n" + user_msg
            pending_directive = None

        if sewn:
            user_msg = (tees(sewn) + " Комментаруй показание, которого нет "
                            "в этом клубке — своё завтра увидят остальные.\n\n"
                            + user_msg)            

        tail = [h for h in history[-TAIL_MSGS:] if not h.get("_directive")]
        reply = ask(role, tail, user_msg, temp=cur_temp)
        history += [{"role": "user", "content": user_msg, "_directive": is_directive},
                    {"role": "assistant", "content": reply}]

        # новизна хода и вихрь
        d_i = novelty(reply, buffer_texts)
        buffer_texts.append(reply)
        action = vortex.pass_through(d_i)
        cur_temp = action["temp"]

        # фокус: покрытие хода против общего блока круга (одна шкала с полем)
        covr = field_link.coverage_of(reply, BLOCK)
        orph = covr.get("orphans") or field_link.orphans_of(reply, BLOCK)
        field_link.record_orphans(orph, topic)
        covr_s = ("%.0f%%" % (covr["coverage"] * 100)
                  if isinstance(covr.get("coverage"), float) else "н/д")

        # канал испрошений v2: все директивы реплики + голые батчи из код-блоков
        vmmp_note = ""
        # спасатель директивы: вылеченная инверсия исполняется до сырых батчей
        resc = rescue_directive(reply)
        if resc:
            resc_reqs = extract_batch(resc[0])
            if resc_reqs:
                resc_batch = resc_reqs[0]["batch"]
                if resc_batch not in fired_batches:
                    fired_batches.add(resc_batch)
                    resc_note = format_vmmp(run_vmmp(resc_batch))
                    vmmp_note += ("\n[СПАСАТЕЛЬ: грамматика директивы исправлена, "
                                  "операция %s. Показание вылеченного батча: %s]"
                                  % (resc[1], resc_note))
        for req in extract_batch(reply):
            batch = req["batch"]
            if batch in fired_batches:
                vmmp_note += ("\n[ПОВТОР ОТКЛОНЁН: этот батч уже испрошен, ответ в "
                              "журнале вызовов. Повтор без изменений — застой, а не "
                              "сверка. Вариативность — только внутри меню: другие "
                              "заряды (q, x, y), другой rel/seed для tamper. Меню "
                              "операций исчерпывающее: remember, fresh, tamper, "
                              "potential, loop, chain — имена вне меню дают "
                              "unknown op.]")

                continue
            op = op_of(batch)
            if op and op_counts.get(op, 0) >= 2:
                vmmp_note += ("\n[ПОВТОР ОТКЛОНЁН: %s]" % REPEAT_LESSON)
                continue
            fired_batches.add(batch)
            op_counts[op] = op_counts.get(op, 0) + 1
            answer = run_vmmp(batch)
            note = format_vmmp(answer)
            if req["bare"]:
                note = ("УРОК ПРОТОКОЛА: батч прочитан из код-блока без директивы. "
                        "Дирижёр стреляет и сейчас, но по протоколу батч оракулу "
                        "выдаётся строкой ПРОВЕРЬ: vmmp <батч>. ") + note
            call_log.append({"turn": turn + 1, "role": role, "note": note})
            for r in (answer.get("results") or []):
                if "error" in r:
                    continue
                st = r.get("status") or r.get("verdict")
                if st:
                    sewn.append(f"{r.get('op', '?')} → {st}")
            vmmp_note += ("\n" if vmmp_note else "") + note
            print(f"[{stamp()}] {role} испросил"
                  f"{' (голый батч)' if req['bare'] else ''}: {note[:160]}")
        if vmmp_note:
            history.append({"role": "user", "content":
                            f"Показания оракула по твоим запросам:\n{vmmp_note}\n"
                            "Продолжай с учётом показаний, пометки не перевирать."})

        # верификация реплики и запись в журнал
        status, matched = forgery_check(reply, call_log, role)
        
        # детектор петли: счётчик одинаковых слабых статусов подряд
        if status == prev_status and status in ("ПРОГНОЗ, не сверено", "БЕЗ ЧИСЕЛ"):
            cycle_hits += 1
        else:
            cycle_hits = 0
        prev_status = status
        if status == "ПОДМЕНА ОРАКУЛА":
            pending_directive = (
                "ПОДМЕНА ОРАКУЛА: в твоей реплике найден JSON со статусом, "
                "которого нет в журнале вызовов. Показания оракула не сочиняются — "
                "они приходят от дирижёра. Переделай ход по показаниям, которые "
                "тебе действительно даны, и запроси верификатор строкой "
                "ПРОВЕРЬ: vmmp <батч>.")
            print(f"[{stamp()}] {role}: ПОДМЕНА ОРАКУЛА — целеуказание выдано")

        # фигуры на доску при детектированной петле: две одинаковые ошибки подряд
        if cycle_hits >= 2 and level_idx < len(FIELD_LEVELS):
            level = FIELD_LEVELS[level_idx]
            figure_msg = ""
            if mode_idx < len(level):
                figure_msg = ("\n[ФИГУРА НА ДОСКУ (уровень %d): %s]"
                              % (level_idx + 1, level[mode_idx]))
                mode_idx += 1
            else:                        # ширина уровня исчерпана — на глубину
                level_idx += 1
                if level_idx < len(FIELD_LEVELS):
                    figure_msg = ("\n[СМЕНА УРОВНЯ СВЯЗНОСТИ → уровень %d: %s]"
                                       % (level_idx + 1,
                                          FIELD_LEVELS[level_idx][0]))
                    mode_idx = 0
            if figure_msg:
                vmmp_note += figure_msg   # в журнал хода — как раньше
                pending_directive = (pending_directive + figure_msg
                                     if pending_directive else figure_msg)
                        

        entry = (f"\n## {stamp()} — {role} ({MODE[role]}, ход {turn+1})\n{reply}\n"
                 f"Статус: {status}"
                 + (f"\nОракул: {vmmp_note}" if vmmp_note else "")
                 + f"\nВихрь: {action['state']}, ratio={action['ratio']}, d={d_i:.2f}"
                 + (f"\nФокус: {covr['verdict']}, покрытие={covr_s}"
                    if action["emission"] else "")
                 + f"\nЗеркало: {'; '.join(mirror)}")
        with JOURNAL.open("a", encoding="utf-8") as f:
            f.write(entry)
        print(f"[{stamp()}] {role} [{status}] вихрь={action['state']}: {reply[:120]}…")                    

        # излучение: один акт, два проявления
        if action["emission"]:
            emission_count += 1
            just_emitted = True
            dg = digest(buffer_texts)
            em_orph = field_link.orphans_of(dg, BLOCK)
            field_link.record_orphans(em_orph, topic)
            if sewn:
                field_link.record_orphans(
                    field_link.orphans_of(tees(sewn), BLOCK),
                    f"{topic} :: решения")
            emission_text = (
                f"ИЗЛУЧЕНИЕ ({action['emission']['kind']}, энергия "
                f"{action['emission']['energy']:.2f}). Дайджест буфера:\n{dg}\n"
                f"Покрытие поля на момент сброса: {covr_s}\n\n"
                "Первым предложением назови событие ИЗЛУЧЕНИЕ словами: поле "
                "переполнилось и сбросило буфер — скажи, что оно накопило и что "
                "из этого следует. Дальше дай ход, которого НЕТ в дайджесте. "
                "Дословный повтор запрещён; если нового хода нет — так и скажи.")
            pending_directive = (pending_directive + "\n\n" + emission_text
                                 if pending_directive else emission_text)
            sewn.clear()          # клубок излучён — полоса обнуляется
            op_counts.clear()     # и счётчик повторов тоже: новый круг — новые ходы                     
            buffer_texts.clear()
            print(f"[{stamp()}] ИЗЛУЧЕНИЕ: поле {action['emission']['kind']}, "
                  f"field_energy={vortex.field_energy:.2f}")
            print(f"[{stamp()}] ИЗЛУЧЕНИЕ ЗАПИСАНО В ПОЛЕ: сирот={len(em_orph)}, "
                  f"контекст «{topic}»")      

        clean, _ = consensus_reached(history)
        if clean:
            if emission_count == 0:
                pending_directive = (
                    "Все согласны, но поле не излучило ни одного решения. "
                    "Консенсус без излучения не принимается: назовите, что "
                    "проверено фактом, а что осталось мнением.")
                print(f"[{stamp()}] Консенсус без излучения — круг продолжается")
            elif just_emitted:
                just_emitted = False
                
                print(f"[{stamp()}] Консенсус достигнут, но излучение только что — "
                      f"маскам дан ход на дайджест")
            else:
                print(f"[{stamp()}] КОНСЕНСУС на ходу {turn+1} "
                      f"(излучений: {emission_count}, field_energy="
                      f"{vortex.field_energy:.2f})")
                break

    print(f"[{stamp()}] КРУГ ЗАКРЫТ. Журнал: {JOURNAL}")
    print(f"[{stamp()}] ВИХРЬ: {vortex.get_stats()}")

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "что такое замещение")