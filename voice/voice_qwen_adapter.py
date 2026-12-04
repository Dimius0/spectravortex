# -*- coding: utf-8 -*-
# voice/voice_qwen_adapter.py — уши поля: мост -> llama-server -> ответ.
#
# Бэкенд по умолчанию: llama.cpp (llama-server.exe) на localhost:8080,
# OpenAI-совместимый эндпоинт /v1/chat/completions — тот, что поднимается:
#   .\llama-server.exe -m E:\models\tiny\Qwen2.5-7B-Instruct-Q4_K_M.gguf --port 8080 --ctx-size 4096 -ngl 99
# Запасной: ollama (--backend ollama).
#
# Запуск:
#   python voice\voice_qwen_adapter.py --ask "что такое поле"
#   python voice\voice_qwen_adapter.py --panel "что такое поле"
#   ... [--deterministic] [--model qwen2.5:7b] [--port 8080] [--bridge ...]

import argparse
import importlib
import json
import time
import urllib.request

SERVER_URL = "http://localhost:{port}/v1/chat/completions"
OLLAMA_URL = "http://localhost:11434/api/generate"
TIMEOUT = 180


def _post(url, payload, timeout=TIMEOUT):
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _split_prompt(prompt):
    """SYSTEM = всё до первого '---', USER = память + вопрос после него."""
    marker = "\n---\n"
    i = prompt.find(marker)
    if i == -1:
        return "", prompt
    return prompt[:i], prompt[i + len(marker):]


def chat_llama_server(messages, port, model, temperature=0.2):
    data = json.loads(_post(SERVER_URL.format(port=port),
                            {"model": model, "messages": messages,
                             "temperature": temperature, "stream": False}))
    return data["choices"][0]["message"]["content"]


def chat_ollama(messages, port, model):
    data = json.loads(_post(OLLAMA_URL,
                            {"model": model, "stream": False,
                             "messages": messages}))
    return data.get("message", {}).get("content", "")


def backend_alive(port, backend):
    try:
        if backend == "ollama":
            urllib.request.urlopen("http://localhost:11434/api/tags", timeout=3).read()
        else:
            urllib.request.urlopen("http://localhost:%d/health" % port, timeout=3).read()
        return True
    except Exception:
        return False


def make_chat(backend, port, model, temperature=0.2):
    if backend == "ollama":
        return lambda messages: chat_ollama(messages, port, model)
    return lambda messages: chat_llama_server(messages, port, model, temperature)


def print_directive(d):
    if d.get("stop"):
        print(">>> Директива: СТОП — модель считает срез достаточным.")
        return
    parts = []
    if d.get("branch"):
        parts.append("ветвь %d" % d["branch"])
    if d.get("deeper"):
        parts.append("глубже на %d" % d["deeper"])
    if parts:
        print(">>> Директива: %s -> follow_up" % ", ".join(parts))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ask")
    ap.add_argument("--panel")
    ap.add_argument("--panel-max", type=int, default=None)
    ap.add_argument("--deterministic", action="store_true")
    ap.add_argument("--backend", choices=["llama-server", "ollama"],
                    default="llama-server")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--model", default=None)
    ap.add_argument("--bridge", default="voice_field_bridge_v24_2")
    args = ap.parse_args()

    question = args.ask or args.panel
    panel = bool(args.panel)
    if not question:
        print("Использование:")
        print('  python voice_qwen_adapter.py --ask "вопрос" [--deterministic]')
        print('  python voice_qwen_adapter.py --panel "вопрос" [--deterministic]')
        return

    if not backend_alive(args.port, args.backend):
        print("Нет бэкенда на порту %d (%s)." % (args.port, args.backend))
        if args.backend == "llama-server":
            print("Подними llama-server:")
            print(r"  cd E:\LLM\llama.cpp\bin")
            print(r"  .\llama-server.exe -m E:\models\tiny\Qwen2.5-7B-Instruct-Q4_K_M.gguf --port 8080 --ctx-size 4096 -ngl 99")
        else:
            print("Подними ollama: ollama serve")
        return

    try:
        bridge = importlib.import_module(args.bridge)
    except ImportError as e:
        print("Мост '%s' не найден: %s" % (args.bridge, e))
        return

    model = args.model or ("qwen2.5:7b" if args.backend == "ollama"
                           else "local-model")
    chat = make_chat(args.backend, args.port, model,
                     temperature=0.0 if args.deterministic else 0.2)

    t0 = time.time()
    if panel:
        kwargs = {"deterministic": args.deterministic}
        if args.panel_max:
            kwargs["max_runs"] = args.panel_max
        p = bridge.panel_adaptive(question, **kwargs)
        prompt = p.get("prompt")
        print("Панель: срезов %d | насыщение: %s | %d мс"
              % (p["n_runs"], "да" if p["saturated"] else "лимит", p["ms"]))
        block_used = p.get("block", "")
    else:
        r = bridge.ask(question, deterministic=args.deterministic)
        prompt = r.get("prompt")
        print("Мост: %s | %d мс" % (r["status"], r["ms"]))
        block_used = r.get("block", "")
    if not prompt:
        print("Поле не нашло точку десанта — промпта нет.")
        return

    system, user = _split_prompt(prompt)
    system = (system + "\n\nПАРАДИГМА ПОЛЯ: мы работаем в парадигме ВММП — "
                        "это гидродинамическая картина мира: вихри, потоки, "
                        "коконы, обменные поля. Всё в этой области описывается "
                        "на языке гидродинамики и топологии вихрей. "
                        "Отвечай словами и образами из блоков памяти.").strip()
    with open("last_prompt.txt", "w", encoding="utf-8") as f:
        f.write("=== SYSTEM ===\n" + system + "\n=== USER ===\n" + user)                    
    print("Модель: %s (%s:%d) | дышим, моргаем глазками, слушаем ушками..." % (model, args.backend, args.port))
    answer = chat([{"role": "system", "content": system},
                   {"role": "user", "content": user}])
    ms = int((time.time() - t0) * 1000)

    print("=" * 60)
    print("ОТВЕТ ПОЛЯ (%d мс):" % ms)
    print(answer)
    try:
        import honesty
        if block_used:
            info = honesty.cover(answer, block_used)
            if "СМЕШАННЫЙ" in info["verdict"]:
                print(">>> Иммунитет: срыв на не-русский (%d фрагм.) — переводим"
                      % len(info["foreign"]))
                answer2 = chat([
                    {"role": "system", "content": system},
                    {"role": "user", "content":
                     "Переведи следующий текст на русский язык ЦЕЛИКОМ. "
                     "Все иероглифы и не-русские слова обязаны стать "
                     "русским текстом. Без перевода оставь только: "
                     "TEES, ВММП, d_c, H. Ничего не добавляй и не удаляй.\n\n"
                     + answer}])
                info2 = honesty.cover(answer2, block_used)
                if "СМЕШАННЫЙ" not in info2["verdict"]:
                    answer = answer2
                    print(">>> Перевод чист — принято.")
                else:
                    print(">>> Перевод не спас: %s" % info2["verdict"])
            honesty.report(answer, block_used)
    except Exception:
        import traceback
        traceback.print_exc()
    print("=" * 60)
    d = bridge.parse_directive(answer or "")
    if d:
        print_directive(d)


if __name__ == "__main__":
    main()