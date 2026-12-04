# -*- coding: utf-8 -*-
# triolog_web.py — простейшая веб-мордочка триолога.
# Только стандартная библиотека. Запуск: python triolog_web.py
# Браузер: http://127.0.0.1:8090
import json, threading, subprocess, sys, pathlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote_plus

ROOT = pathlib.Path(__file__).resolve().parent
STATE = {"running": False, "log": "Готов к работе.\n"}

PAGE = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<title>Триолог</title><style>
body{font-family:monospace;background:#111;color:#ddd;margin:2em}
button{padding:8px 16px;margin-right:10px;background:#2a2a2a;color:#ddd;
border:1px solid #555;cursor:pointer}button:hover{background:#3a3a3a}
input{padding:8px;width:300px;background:#222;color:#ddd;border:1px solid #555}
#out{white-space:pre-wrap;background:#181818;padding:1em;margin-top:1em;
min-height:20em;border:1px solid #333;overflow-y:auto;max-height:40em;
user-select:text}
</style></head><body>
<h2>Триолог v1.3 — панель управления</h2>
<input id="topic" placeholder="тема круга">
<button onclick="go('/circle')">Открыть круг</button>
<button onclick="go('/batch')">Прогон верификатора</button>
<div id="out">…</div>
<script>
const out = document.getElementById('out');
// Выделение «живёт» только внутри #out, не сбрасываясь при кликах по кнопкам
function selectionInLog(){
  const s = window.getSelection();
  if(!s || s.isCollapsed) return false;
  const node = s.anchorNode || s.focusNode;
  return node && out.contains(node.nodeType===1?node:node.parentNode);
}
async function poll(){
  try{
    const r = await fetch('/log');
    const t = await r.text();
    // 1) человек что-то выделяет — не трогаем DOM, выделение сохранится
    if(selectionInLog()) return;
    // 2) текст не изменился — вообще не переписываем узел
    if(out.textContent === t) return;
    // 3) переписываем только при изменении; автоскролл — только если
    //    пользователь сидит внизу (ничего не листает)
    const stick = (out.scrollTop + out.clientHeight) >= out.scrollHeight - 4;
    out.textContent = t;
    if(stick) out.scrollTop = out.scrollHeight;
  }catch(e){ /* сервер моргнул — переживём до следующего тика */ }
}
async function go(path){
  const t = document.getElementById('topic').value;
  await fetch(path+'?topic='+encodeURIComponent(t));
}
setInterval(poll,1500);poll();
</script></body></html>"""

def run_bg(cmd):
    STATE["running"] = True
    p = subprocess.run(cmd, capture_output=True, text=True, cwd=str(ROOT))
    STATE["log"] = (p.stdout or "") + (("\nSTDERR:\n" + p.stderr) if p.stderr else "")
    STATE["running"] = False

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass  # тише, совещаются
    def _send(self, body, ctype="text/html; charset=utf-8"):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))
    def do_GET(self):
        if self.path.startswith("/log"):
            return self._send(STATE["log"], "text/plain; charset=utf-8")
        if self.path.startswith("/batch") and not STATE["running"]:
            self._send("запущен прогон")
            threading.Thread(target=run_bg, args=(
                [sys.executable, "run_batch2.py"],), daemon=True).start()
            return
        if self.path.startswith("/circle") and not STATE["running"]:
            topic = unquote_plus(self.path.split("topic=", 1)[-1]).strip().strip('"') \
                    or "что такое замещение"
            self._send("круг открыт: " + topic)
            threading.Thread(target=run_bg, args=(
                [sys.executable, "triolog_v13.py", topic],), daemon=True).start()
            return
        self._send(PAGE)

if __name__ == "__main__":
    print("Панель триолога: http://127.0.0.1:8090")
    ThreadingHTTPServer(("127.0.0.1", 8090), H).serve_forever()