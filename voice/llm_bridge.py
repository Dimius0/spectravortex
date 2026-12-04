# voice/llm_bridge.py — подключение bridge.ask() к LLM
import json, urllib.request
from voice.bridge import ask

LLM_URL = "http://127.0.0.1:8080/v1/chat/completions"

def ask_llm(question, graph, params=None):
    """bridge.ask() → промпт → LLM → ответ."""
    r = ask(question, graph, params)
    if r["prompt"] is None:
        return {"status": "не найдено", "answer": None, "block": None}
    
    payload = json.dumps({
        "model": "local",
        "messages": [{"role": "user", "content": r["prompt"]}],
        "temperature": 0.2,
    }).encode()
    req = urllib.request.Request(LLM_URL, data=payload,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as resp:
        data = json.load(resp)
    answer = data["choices"][0]["message"]["content"].strip()
    
    return {"status": "ok", "answer": answer, "block": r["block"],
            "branches": len(r["branches"]), "params": r["params"]}