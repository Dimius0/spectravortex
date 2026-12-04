# -*- coding: utf-8 -*-
"""
Триолог v1.1 — дирижёр с оркуляром.
Маски = процедуры (КОНТРОЛЬ/СИНТЕЗ, промт Дипа).
Статус реплики проверяется машиной по полю + арбитром вручную.
После приезда мамки — подставить реальные порты в ENDPOINTS.
"""
import json, re, subprocess, datetime, urllib.request, pathlib

# ---------- конфиг ----------
ENDPOINTS = {
    "математик": "http://127.0.0.1:8080",  # потом: http://127.0.0.1:8082
    "кодер":     "http://127.0.0.1:8080",  # потом: http://127.0.0.1:8083
    "джеси":     "http://127.0.0.1:8080",  # потом: http://127.0.0.1:8081
}
ROLES = list(ENDPOINTS)
MAX_TURNS = 20
MIN_TURNS = 6                   # раньше этого консенсус не признаём
JOURNAL = pathlib.Path("JOURNAL_TRILOG.md")
BRIDGE = r"voice\voice_field_bridge_v24_2.py"

MODE = {"математик": "КОНТРОЛЬ", "кодер": "СИНТЕЗ", "джеси": "КОНТРОЛЬ"}

MASKS = {
    "математик":
        "Ты — математик в круге триолога, режим КОНТРОЛЬ. Цели сверки: каждое число "
        "и каждая формула — против поля; свободная константа либо умирает в измеримом "
        "отношении, либо честно помечается «незнание под числом». Связь по близости "
        "не строить. Невыверенное — помечать [НУЖНА ПРОВЕРКА].",
    "кодер":
        "Ты — кодер-практик в круге триолога, режим СИНТЕЗ. Говоришь работающим кодом. "
        "Каждая связь, не подкреплённая запуском, помечается [ГИПОТЕЗА]. "
        "У каждого предложения — плюс и минус в паре.",
    "джеси":
        "Ты — Джеси в круге триолога, режим КОНТРОЛЬ. Твоя цель сверки: недопомеченные "
        "подмены — гладкие утверждения, выданные за сверку с памятью поля. Уверенность "
        "без пометки — вскрывать прямо и по имени.",
}

NUM_RE = re.compile(r"\d+(?:[.,]\d+)?")

def ask(role, history, user_msg):
    system = MASKS[role]
    msgs = [{"role": "system", "content": system}, *history,
            {"role": "user", "content": user_msg}]
    req = urllib.request.Request(
        ENDPOINTS[role] + "/v1/chat/completions",
        data=json.dumps({"messages": msgs, "temperature": 0}).encode(),  # плёнка одна
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)["choices"][0]["message"]["content"]

def field_panel(topic):
    """Срез памяти поля по теме: ядро консенсуса + хвосты."""
    out = subprocess.run(
        ["python", BRIDGE, "--panel", topic],          # без лишнего аргумента, без shell
        capture_output=True, text=True,
    )
    core, views, grab = [], [], None
    for line in (out.stdout or "").splitlines():
        if "[ЯДРО КОНСЕНСУСА]" in line: grab = core; continue
        if "[ВЗГЛЯДЫ]" in line:         grab = views; continue
        if grab is not None and "[sentence]" in line: grab.append(line.strip())
    return core[:6], views[:4]

def oracle_check(reply, core_lines):
    """Механическая сверка: числа реплики против ядра консенсуса поля."""
    field_nums = {n.replace(",", ".") for n in NUM_RE.findall(" ".join(core_lines))}
    nums = [n.replace(",", ".") for n in NUM_RE.findall(reply)]
    if not nums:
        return "БЕЗ ЧИСЕЛ", []
    hits = [n for n in nums if n in field_nums]
    return ("СВЕРЕНО: поле" if hits else "ПРОГНОЗ, не сверено"), hits

def consensus_reached(history):
    """Поле сошлось: три хода подряд без новых гипотез и требуемых проверок."""
    if len(history) < MIN_TURNS * 2:
        return False
    tail = [h["content"] for h in history[-6:] if h["role"] == "assistant"]
    return len(tail) == 3 and all(
        "[ГИПОТЕЗА" not in t and "[НУЖНА ПРОВЕРКА" not in t for t in tail)

def journal_tail(n=4):
    if not JOURNAL.exists(): return ""
    return "\n".join(JOURNAL.read_text(encoding="utf-8").splitlines()[-n * 12:])

def stamp():
    return datetime.datetime.now().strftime("%d.%m.%Y %H:%M")

def main(topic):
    history = []
    core, views = field_panel(topic)
    opener = (f"Тема круга: {topic}\n\nЯдро консенсуса поля:\n" + "\n".join(core) +
              "\n\nХвосты:\n" + "\n".join(views))
    print(f"[{stamp()}] КРУГ ОТКРЫТ: {topic} | ядро: {len(core)}, хвосты: {len(views)}")
    for turn in range(MAX_TURNS):
        role = ROLES[turn % len(ROLES)]
        context = (f"Хвост журнала:\n{journal_tail()}\n\n{opener}" if turn == 0
                   else f"Хвост журнала:\n{journal_tail()}")
        reply = ask(role, history, context)
        history += [{"role": "user", "content": context},
                    {"role": "assistant", "content": reply}]
        status, hits = oracle_check(reply, core)
        entry = (f"\n## {stamp()} — {role} ({MODE[role]}, ход {turn+1})\n{reply}\n"
                 f"Статус: {status}" + (f" | совпадения: {', '.join(hits)}" if hits else ""))
        with JOURNAL.open("a", encoding="utf-8") as f:
            f.write(entry)
        print(f"[{stamp()}] {role} [{status}]: {reply[:180]}…")
        if consensus_reached(history):
            print(f"[{stamp()}] КОНСЕНСУС на ходу {turn+1} — поле сошлось раньше лимита")
            break
    print(f"[{stamp()}] КРУГ ЗАКРЫТ. Журнал: {JOURNAL}")

if __name__ == "__main__":
    import sys
    main(sys.argv[1] if len(sys.argv) > 1 else "что такое обменное поле")