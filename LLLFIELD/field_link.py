# -*- coding: utf-8 -*-
# field_link.py — шов: триолог <-> поле памяти.
# Эталон круга рождается в поле (bridge), все ответы меряются одной линейкой
# (honesty.cover против ОДНОГО блока), сироты копятся в летопись.

import contextlib
import importlib
import json
import os
import re
import sys
import time
import urllib.request

PORT = 8080
URL = "http://localhost:%d/v1/chat/completions" % PORT
TIMEOUT = 300
MODEL = "local-model"

PARADIGM = ("\n\nПАРАДИГМА ПОЛЯ: мы работаем в парадигме ВММП — "
            "это гидродинамическая картина мира: вихри, потоки, коконы, "
            "обменные поля. Отвечай словами и образами из блоков памяти.")

LEDGER_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "orphans_ledger.json")

bridge = None
honesty = None


def _init():
    global bridge, honesty
    if bridge is not None:
        return
    here = os.path.dirname(os.path.abspath(__file__))
    repo = os.path.dirname(here)
    for d in (os.path.join(repo, "voice"), repo, here):
        if os.path.isdir(d) and d not in sys.path:
            sys.path.insert(0, d)
    try:
        bridge = importlib.import_module("voice_field_bridge_v24_2")
    except ImportError as e:
        raise SystemExit("Мост поля не найден: %s" % e)
    try:
        honesty = importlib.import_module("honesty")
    except ImportError:
        honesty = None  # линейки нет — падаем на свой жаккар и пишем это честно


@contextlib.contextmanager
def _in_repo():
    """Мост может читать память по относительным путям — на время его
    вызова встаём в корень репозитория и возвращаемся обратно."""
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    old = os.getcwd()
    try:
        os.chdir(repo)
        yield
    finally:
        os.chdir(old)


def _post(payload, timeout=TIMEOUT):
    req = urllib.request.Request(
        URL, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def _chat(system, user, temp=0.2):
    data = _post({"model": MODEL,
                  "messages": [{"role": "system", "content": system},
                               {"role": "user", "content": user}],
                  "temperature": temp, "stream": False})
    return data["choices"][0]["message"]["content"]


def _split(prompt):
    marker = "\n---\n"
    i = prompt.find(marker)
    if i == -1:
        return "", prompt
    return prompt[:i], prompt[i + len(marker):]


_NAIVE = re.compile(r"[а-яёa-z0-9]+")

def _tokens(text):
    return set(_NAIVE.findall((text or "").lower()))


def orphans_of(reply, block):
    rb, bb = _tokens(reply), _tokens(block)
    return sorted(rb - bb)


def coverage_of(reply, block):
    """Одна линейка с полем: если honesty доступна — её вердикт и покрытие."""
    if honesty is not None and block:
        try:
            info = honesty.cover(reply, block)
            cov = None
            for k in ("coverage", "cover", "jaccard", "cov"):
                v = info.get(k)
                if isinstance(v, (int, float)):
                    cov = v
                    break
            orph = None
            for k in ("orphans", "сироты"):
                if k in info:
                    orph = info[k]
                    break
            return {"coverage": cov, "verdict": info.get("verdict"),
                    "orphans": orph, "source": "honesty"}
        except Exception:
            pass
    if not block:
        return {"coverage": None, "verdict": "НЕТ БЛОКА", "orphans": [],
                "source": "нет"}
    rb, bb = _tokens(reply), _tokens(block)
    cov = len(rb & bb) / max(len(rb), 1)
    return {"coverage": cov, "verdict": "ЖАККАР (свой)",
            "orphans": sorted(rb - bb), "source": "fallback"}


def record_orphans(orphans, context):
    """Летопись сирот: накопление к ночной пересборке."""
    if not orphans:
        return
    data = {}
    if os.path.exists(LEDGER_FILE):
        try:
            with open(LEDGER_FILE, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = {}
    for o in orphans:
        e = data.setdefault(o, {"count": 0, "contexts": []})
        e["count"] += 1
        if context not in e["contexts"]:
            e["contexts"].append(context)
    tmp = LEDGER_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, LEDGER_FILE)


def reference(question, panel=True, max_runs=None):
    """Эталон круга: панель срезов поля -> промпт -> ответ на том же сервере."""
    _init()
    t0 = time.time()
    with _in_repo():
        if panel:
            kw = {"deterministic": False}
            if max_runs:
                kw["max_runs"] = max_runs
            p = bridge.panel_adaptive(question, **kw)
            prompt, block = p.get("prompt"), p.get("block", "")
            meta = {"n_runs": p.get("n_runs"), "saturated": p.get("saturated")}
        else:
            r = bridge.ask(question, deterministic=False)
            prompt, block = r.get("prompt"), r.get("block", "")
            meta = {}
    if not prompt:
        return None
    system, user = _split(prompt)
    system = (system + PARADIGM).strip()
    answer = _chat(system, user)
    ms = int((time.time() - t0) * 1000)
    cov = coverage_of(answer, block)
    orph = cov.get("orphans") or orphans_of(answer, block)
    record_orphans(orph, question)
    return {"answer": answer, "block": block, "system": system, "user": user,
            "ms": ms, "meta": meta, "coverage": cov.get("coverage"),
            "verdict": cov.get("verdict"), "orphans": orph,
            "cov_source": cov.get("source")}


if __name__ == "__main__":
    q = sys.argv[1] if len(sys.argv) > 1 else "что такое обменное поле"
    ref = reference(q)
    if not ref:
        print("Поле не нашло точку десанта.")
        raise SystemExit(1)
    print("Панель:", ref["meta"], "| %d мс" % ref["ms"])
    print("=" * 60)
    print(ref["answer"])
    print("=" * 60)
    cov = ref["coverage"]
    pct = ("%.0f%%" % (cov * 100)) if isinstance(cov, float) else "н/д"
    print("Честность: покрытие %s | %s | линейка: %s"
          % (pct, ref["verdict"], ref["cov_source"]))
    print("Сироты:", ", ".join(ref["orphans"]))
