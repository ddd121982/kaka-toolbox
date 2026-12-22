import json, os, re, threading, time, urllib.request, urllib.error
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
state = {"started": datetime.now(CST).isoformat(timespec="seconds"), "checks": {}, "hooks": [], "hot": [], "hot_seen": {}, "weather": {}, "funds": {}, "makefun": [], "github": [], "priceai": {}, "welfare": [], "welfare_seen": []}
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


HOT_URL = "https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc"
def hot_loop():
    while True:
        try:
            req = urllib.request.Request(HOT_URL, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36"})
            with urllib.request.urlopen(req, timeout=20) as r:
                data = json.loads(r.read().decode("utf-8", "replace")).get("data", [])
            now = datetime.now(CST).isoformat(timespec="seconds")
            items = []
            for i, d in enumerate(data[:50]):
                title = d.get("Title", "").strip()
                if not title: continue
                items.append({"rank": i+1, "title": title, "label": d.get("Label", ""),
                              "url": f"https://www.toutiao.com/trending/{d.get('ClusterId','')}/"})
                with lock:
                    seen = state["hot_seen"].setdefault(title, {"first": now, "count": 0, "best": 99})
                seen["count"] += 1; seen["best"] = min(seen["best"], i+1); seen["last"] = now
            with lock:
                state["hot"] = items; state["hot_at"] = now
                if len(state["hot_seen"]) > 2000:
                    state["hot_seen"] = dict(list(state["hot_seen"].items())[-1000:])
            log("hot", f"头条热榜更新 {len(items)} 条，榜首：{items[0]['title'] if items else '-'}")
        except Exception as e:
            log("hot-err", type(e).__name__)
        time.sleep(1800)


def fetch_json(url, headers=None):
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=headers or {"User-Agent": "kaka-toolbox/1.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception as e:
            last = e; time.sleep(2 * (attempt + 1))
    raise last

def weather_loop():
    cities = [("广州", 23.13, 113.26), ("佛山", 23.02, 113.12), ("郑州", 34.75, 113.62),
              ("济南", 36.65, 116.99), ("成都", 30.57, 104.07), ("南京", 32.06, 118.80)]
    while True:
        out = {}
        for name, lat, lon in cities:
            try:
                d = fetch_json(f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
                               "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code"
                               "&timezone=Asia%2FShanghai&forecast_days=4")["daily"]
                out[name] = [{"date": d["time"][i], "max": d["temperature_2m_max"][i],
                              "min": d["temperature_2m_min"][i], "rain%": d["precipitation_probability_max"][i],
                              "code": d["weather_code"][i]} for i in range(len(d["time"]))]
            except Exception as e:
                out[name] = {"err": type(e).__name__}
        with lock:
            state["weather"] = out; state["weather_at"] = datetime.now(CST).isoformat(timespec="seconds")
        time.sleep(3600)

FUNDS = [("017641", "摩根标普500"), ("020602", "红利低波"), ("110037", "易方达纯债"), ("519697", "交银优势行业")]
def fund_loop():
    while True:
        out = {}
        for code, name in FUNDS:
            try:
                d = fetch_json(f"https://api.fund.eastmoney.com/f10/lsjz?fundCode={code}&pageIndex=1&pageSize=1",
                               {"User-Agent": "Mozilla/5.0", "Referer": "https://fundf10.eastmoney.com/"})
                row = d["Data"]["LSJZList"][0]
                out[code] = {"name": name, "date": row["FSRQ"], "nav": row["DWJZ"], "chg%": row["JZZZL"]}
            except Exception as e:
                out[code] = {"name": name, "err": type(e).__name__}
        with lock:
            state["funds"] = out; state["funds_at"] = datetime.now(CST).isoformat(timespec="seconds")
        time.sleep(21600)

def makefun_loop():
    seen = set()
    while True:
        try:
            d = fetch_json("https://make.fun/api/competitions?status=open&limit=200")
            items = d.get("items", d if isinstance(d, list) else [])
            free = []
            for it in items:
                fee = it.get("entryFeeUsd")
                if fee not in (None, 0, 0.0):
                    continue
                if (it.get("deadline") or "") < datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"):
                    continue
                free.append({"title": it.get("title"), "reward": it.get("rewardAmount"),
                             "deadline": it.get("deadline"), "subs": it.get("submissionCount"),
                             "url": "https://make.fun" + (it.get("url") or "")})
                if it.get("id") and it["id"] not in seen:
                    if seen:
                        log("makefun-new", f"{it.get('title')} ${it.get('rewardAmount')}")
                    seen.add(it["id"])
            free.sort(key=lambda x: -(x["reward"] or 0))
            with lock:
                state["makefun"] = free[:20]; state["makefun_at"] = datetime.now(CST).isoformat(timespec="seconds")
        except Exception as e:
            log("makefun-err", type(e).__name__)
        time.sleep(1800)

def github_loop():
    while True:
        try:
            since = (datetime.now(CST) - timedelta(days=7)).strftime("%Y-%m-%d")
            d = fetch_json(f"https://api.github.com/search/repositories?q=muse+created:>{since}&sort=stars&order=desc&per_page=10",
                           {"User-Agent": "kaka-toolbox", "Accept": "application/vnd.github+json"})
            items = [{"name": r["full_name"], "stars": r["stargazers_count"],
                      "desc": (r.get("description") or "")[:120], "url": r["html_url"],
                      "created": r["created_at"][:10]} for r in d.get("items", [])]
            with lock:
                state["github"] = items; state["github_at"] = datetime.now(CST).isoformat(timespec="seconds")
        except Exception as e:
            log("github-err", type(e).__name__)
        time.sleep(21600)


import html as _html
def priceai_loop():
    url = "https://priceai.cc/products/chatgpt-plus"
    while True:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=25) as r:
                page = r.read().decode("utf-8", "replace")
            text = re.sub(r"<script.*?</script>", "", page, flags=re.S)
            text = _html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)))
            offers = []
            for row in re.split(r"(?=有货 库存 \d+ )", text)[1:]:
                m = re.match(r"有货 库存 (\d+) (.*?) ¥([\d.]+)", row)
                if not m: continue
                if "商品风险" in row.split("前往购买")[0]: continue
                offers.append({"price": float(m.group(3)), "stock": int(m.group(1)),
                               "desc": m.group(2)[-90:]})
            offers.sort(key=lambda x: x["price"])
            best = offers[0] if offers else None
            with lock:
                state["priceai"] = {"at": datetime.now(CST).isoformat(timespec="seconds"),
                                    "best": best, "top": offers[:5], "target": 6.0}
            if best and best["price"] <= 6.0:
                log("price-alert", f"GPT试用号无风险最低 ¥{best['price']} 库存{best['stock']} {best['desc']}")
        except Exception as e:
            log("priceai-err", type(e).__name__)
        time.sleep(600)

AI_KW = ["chatgpt","claude","gemini","codex","openai","anthropic","api","token","ai额度","ai会员","ai模型","ai工具","ai studio","qoder","cursor","copilot","deepseek","kimi","豆包","通义","智谱","免费额度","额度重置","llm","大模型","编程 agent","编码agent","free credit","free tier","free plan","credits"]
AI_KW_BROAD = AI_KW + ["免费","额度","会员","pro","token"]
# 链接型聚合源: (src名, 首页, 详情链接路径特征, 每源上限)
WELFARE_SOURCES = [
    ("yangmaogo", "https://yangmaogo.cloud/", "/leads/", 10),
    ("aifree", "https://aifree.dev/", "/offer/", 8),
    ("freetokens", "https://freetokens.custats.info/", "offers/", 8),
]
def _fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read().decode("utf-8", "replace")
def _sig(title):
    t = title.lower()
    words = set(re.findall(r"[a-z][a-z0-9.+-]{2,}", t))
    nums = set(re.findall(r"\d+(?:\.\d+)?[万亿mk]?", t))
    cn = set(re.findall(r"[一-鿿]{2,4}", t))
    return words | nums, cn
def _is_dup(a, b):
    wa, ca = _sig(a); wb, cb = _sig(b)
    # 拉丁实体+数字高度重叠 = 同一福利
    if wa and wb:
        inter = len(wa & wb)
        if inter >= 2 and inter / min(len(wa), len(wb)) >= 0.6:
            return True
        # 产品名(首个拉丁词)相同且共享一个数字
        la = re.findall(r"[a-z][a-z0-9.+-]{2,}", a.lower())
        lb = re.findall(r"[a-z][a-z0-9.+-]{2,}", b.lower())
        na = set(re.findall(r"\d+(?:\.\d+)?", a)); nb = set(re.findall(r"\d+(?:\.\d+)?", b))
        if la and lb and la[0] == lb[0] and na & nb:
            return True
    # 中文标题近重复
    if ca and cb and len(ca & cb) / min(len(ca), len(cb)) >= 0.75:
        return True
    return False
def _dedupe(items):
    kept = []
    for it in items:
        hit = None
        for k in kept:
            if _is_dup(it["title"], k["title"]):
                hit = k; break
        if hit is None:
            kept.append(it)
        elif len(it["title"]) > len(hit["title"]) + 20:
            hit.update(it)  # 信息更全的覆盖,保留位置
    return kept
PERQ_CATS = {"llm api", "agents/automation", "cloud/gpu", "voice/audio", "image/video", "dev tools"}
def _fetch_perq(now):
    # Perq 官方搜索API(免key): 最新+免申请, 客户端再按类目过滤掉数据库/可观测等非AI额度
    d = fetch_json("https://perq.sh/api/search?q=&sort=newest&no_application=true&limit=40",
                   {"User-Agent": "kaka-toolbox/1.0"})
    out = []
    for r in d.get("results", []):
        if r.get("status") != "live":
            continue
        if (r.get("category") or "").lower() not in PERQ_CATS:
            continue
        title = f"{r.get('vendor','')}: {r.get('credit_value') or ''}".strip(" :")
        if len(title) < 12:
            continue
        out.append({"src": "perq", "title": title[:220],
                    "at": r.get("first_seen") or now, "url": r.get("perq_url") or ""})
        if len(out) >= 10:
            break
    return out
TOKENMOST_TYPES = ("注册赠送", "限时活动", "免费模型", "长期免费", "长期活动", "学生通道", "订阅赠送")
def _fetch_tokenmost(now):
    # TokenMost RSS: 按pubDate倒序, 只留免费类(排除付费折扣/长期低价/情报/避雷)
    from email.utils import parsedate_to_datetime
    page = _fetch("https://tokenmost.com/rss.xml")
    rows = []
    for it in re.findall(r"<item>(.*?)</item>", page, re.S):
        def g(tag):
            m = re.search(rf"<{tag}>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</{tag}>", it, re.S)
            return _html.unescape(m.group(1)).strip() if m else ""
        title, url, desc = g("title"), g("link"), g("description")
        if not desc.startswith(TOKENMOST_TYPES):
            continue
        if len(title) < 12 or not any(k in title.lower() for k in AI_KW_BROAD):
            continue
        try:
            ts = parsedate_to_datetime(g("pubDate")).timestamp()
        except Exception:
            ts = 0
        rows.append((ts, {"src": "tokenmost", "title": title[:220], "at": g("pubDate") or now, "url": url}))
    rows.sort(key=lambda x: -x[0])  # 稳定排序: 同日保持feed原序
    return [r[1] for r in rows[:10]]
# 清单30条按源配额, 保证新源进得来、旧源不被挤没; 配额不满用剩余条目按原序补
WELFARE_QUOTA = {"exskill": 9, "yangmaogo": 6, "aifree": 4, "freetokens": 3, "perq": 4, "tokenmost": 4}
def _quota_cap(items, total=30):
    kept, rest, counts = [], [], {}
    for it in items:
        q = WELFARE_QUOTA.get(it["src"], 0)
        if counts.get(it["src"], 0) < q:
            kept.append(it); counts[it["src"]] = counts.get(it["src"], 0) + 1
        else:
            rest.append(it)
    for it in rest:
        if len(kept) >= total:
            break
        kept.append(it)
    return kept[:total]
def welfare_loop():
    seen = set()
    first = True
    while True:
        items = []
        now = datetime.now(CST).strftime("%Y年%m月%d日 %H:%M CST")
        try:
            page = _fetch("https://wool.exskill.com/zh/")
            text = re.sub(r"<script.*?</script>", "", page, flags=re.S)
            text = re.sub(r"<style.*?</style>", "", text, flags=re.S)
            text = _html.unescape(re.sub(r"<[^>]+>", "\n", text))
            lines = [l.strip() for l in text.splitlines() if len(l.strip()) > 8]
            for i, l in enumerate(lines):
                if l.startswith("首次抓到") and i + 1 < len(lines):
                    title = lines[i+1][:220]
                    if any(k in title.lower() for k in AI_KW):
                        url = lines[i+2] if i+2 < len(lines) and lines[i+2].startswith("http") else ""
                        if sum(1 for x in items if x["src"] == "exskill") < 15:
                            items.append({"src": "exskill", "title": title, "at": l.replace("首次抓到 ", ""), "url": url})
        except Exception as e:
            log("welfare-err", "exskill " + type(e).__name__)
        for src_name, home, marker, cap in WELFARE_SOURCES:
            try:
                page = _fetch(home)
                got = 0
                seen_href = set()
                for href, inner in re.findall(r'href="([^"]+)"[^>]*>(.*?)</a>', page, re.S):
                    if marker not in href or href in seen_href or "#" in href:
                        continue
                    seen_href.add(href)
                    title = _html.unescape(re.sub(r"<[^>]+>", " ", inner))
                    title = re.sub(r"\s+", " ", title).strip()
                    # freetokens 链接文本含分类前缀,截掉
                    title = re.sub(r"^(API providers|Coding|Image|Voice|Video|Ambassador|Startup programs|Student|OSS program)\s+(under review\s+)?", "", title)
                    if len(title) < 12:  # freetokens 链接文本是 Details,标题在 slug 里
                        slug = href.rstrip("/").split("/")[-1].replace(".html", "")
                        title = slug.replace("-", " ").title()
                    if len(title) < 12 or not any(k in title.lower() for k in AI_KW_BROAD):
                        continue
                    url = href if href.startswith("http") else home.rstrip("/") + "/" + href.lstrip("/")
                    items.append({"src": src_name, "title": title[:220], "at": now, "url": url})
                    got += 1
                    if got >= cap:
                        break
            except Exception as e:
                log("welfare-err", src_name + " " + type(e).__name__)
        try:
            req = urllib.request.Request("https://linux.do/c/welfare/36.json", headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=25) as r:
                data = json.loads(r.read().decode("utf-8", "replace"))
            for t in data.get("topic_list", {}).get("topics", [])[:30]:
                title = t.get("title", "")
                if any(k in title.lower() for k in AI_KW):
                    items.append({"src": "linuxdo", "title": title[:220], "at": t.get("created_at", ""), "url": "https://linux.do/t/" + str(t.get("id"))})
        except Exception as e:
            log("welfare-err", "linuxdo " + type(e).__name__)
        for src_name, fn in (("perq", _fetch_perq), ("tokenmost", _fetch_tokenmost)):
            try:
                items.extend(fn(now))
            except Exception as e:
                log("welfare-err", src_name + " " + type(e).__name__)
        items = _quota_cap(_dedupe(items))
        def key(it):
            w, _ = _sig(it["title"])
            return "|".join(sorted(w)) or it["title"][:60]
        new = [it for it in items if key(it) not in seen]
        for it in items:
            seen.add(key(it))
        with lock:
            state["welfare"] = items
            state["welfare_at"] = datetime.now(CST).isoformat(timespec="seconds")
            state["welfare_seen"] = list(seen)[-300:]
        if not first:
            for it in new[:5]:
                log("ai-welfare", f"[{it['src']}] {it['title']} {it.get('url','')}")
        first = False
        time.sleep(3600)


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
h+='<div class=card><b>🔥 头条热榜</b> <small>'+(d.hot_at||'')+' 每30分钟更新</small><br>'+(d.hot||[]).slice(0,20).map(x=>'<small>'+x.rank+'. <a style="color:#93c5fd" href="'+x.url+'" target=_blank>'+x.title+'</a></small>').join('<br>')+'</div>';
h+='<div class=card><b>🌦 天气哨兵</b> <small>'+(d.weather_at||'')+'</small><br>'+Object.entries(d.weather||{}).map(([c,v])=>'<small>'+c+': '+(Array.isArray(v)?v.map(x=>x.date.slice(5)+' '+x.min+'~'+x.max+'℃ 雨'+x['rain%']+'%').join(' · '):'查不到')+'</small>').join('<br>')+'</div>';
h+='<div class=card><b>📈 基金净值</b> <small>'+(d.funds_at||'')+'</small><br>'+Object.entries(d.funds||{}).map(([c,v])=>'<small>'+v.name+' '+c+': '+(v.nav?v.nav+' ('+v['chg%']+'%, '+v.date+')':'查不到')+'</small>').join('<br>')+'</div>';
h+='<div class=card><b>💰 make.fun 免费任务</b> <small>'+(d.makefun_at||'')+'</small><br>'+(d.makefun||[]).slice(0,10).map(x=>'<small>$'+x.reward+' <a style="color:#93c5fd" href="'+x.url+'" target=_blank>'+x.title+'</a> · '+x.subs+'交 · 截止'+(x.deadline||'').slice(0,10)+'</small>').join('<br>')+'</div>';
h+='<div class=card><b>🐙 GitHub Muse 新项目(7天)</b> <small>'+(d.github_at||'')+'</small><br>'+(d.github||[]).map(x=>'<small>★'+x.stars+' <a style="color:#93c5fd" href="'+x.url+'" target=_blank>'+x.name+'</a> '+x.desc+'</small>').join('<br>')+'</div>';
h+='<div class=card><b>🏷 GPT试用号盯价</b> <small>'+((d.priceai||{}).at||'')+' 目标≤¥6 已排除商品风险</small><br>'+(((d.priceai||{}).top||[]).map(x=>'<small>¥'+x.price+' 库存'+x.stock+' '+x.desc+'</small>').join('<br>')||'<small>暂无</small>')+'</div>';
h+='<div class=card><b>🐑 AI福利哨兵</b> <small>'+(d.welfare_at||'')+' 每小时抓exskill+羊毛Go+aifree+freetokens+Perq+TokenMost+linuxdo 跨源去重 只留AI相关</small><br>'+((d.welfare||[]).map(x=>'<small>['+x.src+'] '+x.title+'</small>').join('<br>')||'<small>暂无</small>')+'</div>';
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
        elif self.path == "/api/hot":
            with lock: snap = {"at": state.get("hot_at"), "hot": state["hot"],
                               "persistent": sorted(state["hot_seen"].items(), key=lambda kv: -kv[1]["count"])[:30]}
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
    threading.Thread(target=hot_loop, daemon=True).start()
    threading.Thread(target=github_loop, daemon=True).start()
    threading.Thread(target=priceai_loop, daemon=True).start()
    threading.Thread(target=makefun_loop, daemon=True).start()
    threading.Thread(target=fund_loop, daemon=True).start()
    threading.Thread(target=weather_loop, daemon=True).start()
    threading.Thread(target=welfare_loop, daemon=True).start()
    port = int(os.environ.get("PORT", "3001"))
    log("boot", f"toolbox started on {port}")
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
