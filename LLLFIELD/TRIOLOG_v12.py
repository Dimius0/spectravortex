# -*- coding: utf-8 -*-
"""
Триолог v1.2 — дирижёр с оркуляром и каналом испрошений.
Маски = процедуры (КОНТРОЛЬ/СИНТЕЗ). Реплика маски может содержать
строку: ИСПРОСИ: vmmp <json-батч>  — дирижёр исполняет его через
vmmp_tools.py и результат подкладывает в следующий ход.
"""
import json, re, subprocess, sys, datetime, urllib.request, pathlib

# ---------- конфиг ----------
ROOT = pathlib.Path(__file__).resolve().parent          # папка триолога
VMMP_DIR = ROOT
ENDPOINTS = {
    "математик": "http://127.0.0.1:8080",  # потом: http://127.0.0.1:8082
    "кодер":     "http://127.0.0.1:8080",  # потом: http://127.0.0.1:8083
    "джеси":     "http://127.0.0.1:8080",  # потом: http://127.0.0.1:8081
}
ROLES = list(ENDPOINTS)
MAX_TURNS = 20
MIN_TURNS = 6
JOURNAL = ROOT / "JOURNAL_TRILOG.md"
BRIDGE = VMMP_DIR / "vmmp_tools.py"

MODE = {"математик": "КОНТРОЛЬ", "кодер": "СИНТЕЗ", "джеси": "КОНТРОЛЬ"}

MASKS = {
    "математик":
        "Ты — математик в круге триолога, режим КОНТРОЛЬ. Цели сверки: каждое число "
        "и каждая формула — против поля; свободная константа либо умирает в измеримом "
        "отношении, либо честно помечается «незнание под числом». Связь по близости "
        "не строить. Невыверенное — помечать [НУЖНА ПРОВЕРКА]. Ты можешь запрашивать "
        "показания верификатора поля строкой вида:\n"
        "ИСПРОСИ: vmmp [[\"remember\", {\"charges\": [[1.0, 32, 32], [-1.0, 20, 20]]}]]\n"
        "— результат вернётся в следующем ходе с пометкой [СВЕРЕНО: vmmp_core]. "
        "Не интерпретируй показания как подтверждение онтологии: верификатор — "
        "детектор подмен памяти, а не арбитр физики.",
    "кодер":
        "Ты — кодер-практик в круге триолога, режим СИНТЕЗ. Говоришь работающим кодом. "
        "Каждая связь, не подкреплённая запуском, помечается [ГИПОТЕЗА]. "
        "У каждого предложения — плюс и минус в паре. Ты можешь запрашивать "
        "показания верификатора строкой ИСПРОСИ: vmmp <json-батч> — как математик.",
    "джеси":
        "Ты — Джеси в круге триолога, режим КОНТРОЛЬ. Твоя цель сверки: недопомеченные "
        "подмены — гладкие утверждения, выданные за сверку с памятью поля. Уверенность "
        "без пометки — вскрывать прямо и по имени. Ты можешь запрашивать верификатор "
        "строкой ИСПРОСИ: vmmp <json-батч>, в том числе чтобы показать, как подмена "
        "выглядит на поле (например tamper с малым rel).",
}

NUM_RE = re.compile(r"\d+(?:[.,]\d+)?")
ISPROSI_RE = re.compile(r"ИСПРОСИ:\s*vmmp\s+($$.*$$)", re.S)

def ask(role, history, user_msg):
    msgs = [{"role": "system", "content": MASKS[role]}, *history,
            {"role": "user", "content": user_msg}]
    req = urllib.request.Request(
        ENDPOINTS[role] + "/v1/chat/completions",
        data=json.dumps({"messages": msgs, "temperature": 0}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)["choices"][0]["message"]["content"]

def run_vmmp(batch_json):
    """Один батч через мост. Возвращает словарь {ok, results|error}."""
    try:
        ops = json.loads(batch_json)
        if not isinstance(ops, list):
            return {"ok": False, "error": "батч должен быть JSON-списком"}
    except json.JSONDecodeError as e:
        return {"ok": False, "error": "невалидный JSON: %s" % e}
    try:
        p = subprocess.run([sys.executable, str(BRIDGE), json.dumps(ops)],
                           capture_output=True, text=True, timeout=300)
        return {"ok": True, **json.loads(p.stdout)}
    except Exception as e:
        return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}

def format_vmmp(answer):
    """Ответ оракула -> короткий текст для контекста."""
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

def oracle_check(reply, core_lines):
    field_nums = {n.replace(",", ".") for n in NUM_RE.findall(" ".join(core_lines))}
    nums = [n.replace(",", ".") for n in NUM_RE.findall(reply)]
    if not nums:
        return "БЕЗ ЧИСЕЛ", []
    hits = [n for n in nums if n in field_nums]
    return ("СВЕРЕНО: поле" if hits else "ПРОГНОЗ, не сверено"), hits

def consensus_reached(history):
    if len(history) < MIN_TURNS * 2:
        return False
    tail = [h["content"] for h in history[-6:] if h["role"] == "assistant"]
    return len(tail) == 3 and all(
        "[ГИПОТЕЗА" not in t and "[НУЖНА ПРОВЕРКА" not in t for t in tail)

def stamp():
    return datetime.datetime.now().strftime("%d.%m.%Y %H:%M")

def main(topic):
    history = []
    print(f"[{stamp()}] КРУГ ОТКРЫТ: {topic}")
    # нулевой срез поля: прогреваем эталон, чтобы маски знали его лицо
    warm = run_vmmp(json.dumps([["remember",
        {"charges": [[1.0, 32, 32], [-1.0, 20, 20]]}]]))
    warm_line = format_vmmp(warm) if warm.get("ok") else "эталон недоступен"
    opener = (f"Тема круга: {topic}\n\n"
              f"Показания верификатора поля (эталон):\n{warm_line}\n\n"
              "Правила круга: утверждения без пометки считаются прогнозами; "
              "запрос оракула — строкой ИСПРОСИ: vmmp <json-батч>; "
              "верификатор — детектор подмен памяти, не арбитр физики.")
    for turn in range(MAX_TURNS):
        role = ROLES[turn % len(ROLES)]
        reply = ask(role, history, opener if turn == 0 else
                    "(продолжай круг; показания оракула — в журнале ниже)")
        history += [{"role": "user", "content": opener if turn == 0 else
                     "(продолжай круг)"},
                    {"role": "assistant", "content": reply}]
        # канал испрошений
        m = ISPROSI_RE.search(reply)
        vmmp_note = ""
        if m:
            answer = run_vmmp(m.group(1))
            vmmp_note = format_vmmp(answer)
            print(f"[{stamp()}] {role} ИСПРОСИЛ: {vmmp_note[:160]}")
            history += [{"role": "user", "content":
                         f"Показания оракула по твоему запросу:\n{vmmp_note}\n"
                         "Продолжай с учётом показаний, пометки не перевирать."}]
        status, hits = oracle_check(reply, [])
        entry = (f"\n## {stamp()} — {role} ({MODE[role]}, ход {turn+1})\n{reply}\n"
                 f"Статус: {status}" + (f" | совпадения: {', '.join(hits)}" if hits else "")
                 + (f"\nОракул: {vmmp_note}" if vmmp_note else ""))
        with JOURNAL.open("a", encoding="utf-8") as f:
            f.write(entry)
        print(f"[{stamp()}] {role} [{status}]: {reply[:160]}…")
        if consensus_reached(history):
            print(f"[{stamp()}] КОНСЕНСУС на ходу {turn+1} — поле сошлось раньше лимита")
            break
    print(f"[{stamp()}] КРУГ ЗАКРЫТ. Журнал: {JOURNAL}")

if __name__ == "__main__":
    import sys
    main(sys.argv[1] if len(sys.argv) > 1 else "что такое замещение")
