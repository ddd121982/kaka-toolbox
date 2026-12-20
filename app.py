import json, os, threading, time, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import datetime, timezone, timedelta

CST = timezone(timedelta(hours=8))
DATA = os.environ.get("DATA_DIR", "/app/data")
os.makedirs(DATA, exist_ok=True)
LOG_FILE = os.path.join(DATA, "toolbox-log.jsonl")

TARGETS = [
    {"name": "手机中继 relay", "url": "https://relay.kaka-relay.xyz"},
    {"name": "今日头条", "url": "https://www.toutiao.com"},
    {"name": "make.fun", "url": "https://make.fun"},
    {"name": "GitHub", "url": "https://github.com/ddd121982"},
]
state = {"started": datetime.now(CST).isoformat(timespec="seconds"), "checks": {}, "hooks": []}
lock = threading.Lock()

def log(kind, msg):
    line = {"t": datetime.now(CST).isoformat(timespec="seconds"), "kind": kind, "msg": str(msg)[:500]}
    with lock:
        state["hooks"] = (state["hooks"] + [line])[-50:]
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    except Exception:
        pass

def check(url):
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "kaka-toolbox/1.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return {"ok": r.status < 400, "code": r.status, "ms": int((time.time()-t0)*1000)}
    except urllib.error.HTTPError as e:
        return {"ok": e.code < 500, "code": e.code, "ms": int((time.time()-t0)*1000)}
    except Exception as e:
        return {"ok": False, "code": None, "ms": int((time.time()-t0)*1000), "err": type(e).__name__}

def monitor_loop():
    while True:
        for t in TARGETS:
            res = check(t["url"])
            res["at"] = datetime.now(CST).isoformat(timespec="seconds")
            with lock:
                prev = state["checks"].get(t["name"], {})
                state["checks"][t["name"]] = {**t, **res}
            if prev.get("ok") is True and not res["ok"]:
                log("alert", f"{t['name']} 挂了 code={res['code']}")
            elif prev.get("ok") is False and res["ok"]:
                log("recover", f"{t['name']} 恢复了")
        time.sleep(300)

PAGE = """<!doctype html><html lang=zh><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>卡卡工具箱</title>
<style>body{font-family:system-ui;margin:24px;background:#0f172a;color:#e2e8f0}
.card{background:#1e293b;border-radius:12px;padding:16px;margin:12px 0}
.ok{color:#4ade80}.bad{color:#f87171}small{color:#94a3b8}</style>
<h2>🧰 卡卡工具箱</h2><div id=app>加载中…</div>
<script>
async function load(){const d=await(await fetch('/api/status')).json();
let h='<div class=card><small>启动于 '+d.started+' · 每5分钟检查一次</small></div>';
for(const c of Object.values(d.checks)){h+='<div class=card><b>'+c.name+'</b> '+
(c.ok?'<span class=ok>● 在线</span>':'<span class=bad>● 异常</span>')+
'<br><small>'+c.url+' · '+(c.code||c.err||'')+' · '+c.ms+'ms · '+c.at+'</small></div>'}
h+='<div class=card><b>最近事件</b><br>'+(d.hooks.slice(-10).reverse().map(x=>'<small>'+x.t+' ['+x.kind+'] '+x.msg+'</small>').join('<br>')||'<small>暂无</small>')+'</div>';
document.getElementById('app').innerHTML=h}
load();setInterval(load,30000)
</script></html>"""

class H(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path == "/":
            self._send(200, PAGE, "text/html; charset=utf-8")
        elif self.path == "/health":
            self._send(200, json.dumps({"ok": True}))
        elif self.path == "/api/status":
            with lock: snap = json.loads(json.dumps(state))
            self._send(200, json.dumps(snap, ensure_ascii=False))
        else:
            self._send(404, json.dumps({"err": "not found"}))
    def do_POST(self):
        if self.path == "/hook":
            n = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(min(n, 4096)).decode("utf-8", "replace")
            log("hook", body)
            self._send(200, json.dumps({"ok": True}))
        else:
            self._send(404, json.dumps({"err": "not found"}))
    def log_message(self, *a): pass

if __name__ == "__main__":
    threading.Thread(target=monitor_loop, daemon=True).start()
    port = int(os.environ.get("PORT", "3001"))
    log("boot", f"toolbox started on {port}")
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
