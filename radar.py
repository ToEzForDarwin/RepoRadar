"""Repo Radar: GitHub'daki en iyi repoları konu başlıklarına göre izler.
Sadece Python standart kütüphanesi kullanır. Kullanım:
  pythonw radar.py            -> arka planda çalışır, pencereyi açar
  pythonw radar.py --no-open  -> Windows açılışında (pencere açmadan)
  python  radar.py --once     -> bir kez günceller ve çıkar
"""
import json, os, sys, time, threading, subprocess, urllib.request, urllib.parse, urllib.error, webbrowser, shutil, re
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
LATEST = os.path.join(DATA, "latest.json")
HISTORY = os.path.join(DATA, "history.json")
LOG = os.path.join(DATA, "radar.log")
os.makedirs(DATA, exist_ok=True)
if sys.stderr is None or sys.stdout is None:  # pythonw: konsol yok, hataları dosyaya yaz
    _f = open(os.path.join(DATA, "errors.log"), "a", encoding="utf-8", buffering=1)
    sys.stderr = sys.stderr or _f
    sys.stdout = sys.stdout or _f
_lock = threading.Lock()
status = {"running": False, "message": "", "progress": ""}


def log(msg):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass
    if sys.stdout:
        try: print(line)
        except Exception: pass


_errors = []  # panelde gösterilen son hatalar: {"at", "msg", "n"}


def err(msg):
    """Hatayı log'a yazar ve panelde gösterilmek üzere saklar."""
    log(msg)
    short = str(msg).strip().splitlines()[-1][:300] if str(msg).strip() else "Bilinmeyen hata"
    now = datetime.now().isoformat(timespec="seconds")
    for e in _errors:
        if e["msg"] == short:
            e.update(at=now, n=e["n"] + 1); return
    _errors.append({"at": now, "msg": short, "n": 1})
    del _errors[:-20]


def _thread_hook(a):
    import traceback
    err("Beklenmeyen hata: " + "".join(traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback)))


threading.excepthook = _thread_hook


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, path)


def config():
    return load_json(os.path.join(BASE, "categories.json"), {})


TOKEN_FILE = os.path.join(DATA, "token.txt")


def get_token():
    try:
        with open(TOKEN_FILE, encoding="utf-8") as f:
            t = f.read().strip()
            if t: return t
    except OSError:
        pass
    return config().get("github_token") or os.environ.get("GITHUB_TOKEN", "")


def gh_get(path, token):
    req = urllib.request.Request("https://api.github.com" + path, headers={
        "Accept": "application/vnd.github+json", "User-Agent": "repo-radar", "Authorization": "Bearer " + token})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def gh_send(method, path, token, body):
    req = urllib.request.Request("https://api.github.com" + path, method=method,
        data=json.dumps(body).encode("utf-8"), headers={
        "Accept": "application/vnd.github+json", "User-Agent": "repo-radar", "Authorization": "Bearer " + token,
        "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def fetch_mine(token):
    """Kendi hesabının repoları (gizliler dahil). Sadece okur."""
    me = gh_get("/user", token)
    repos = []
    for page in range(1, 4):
        items = gh_get(f"/user/repos?per_page=100&page={page}&sort=pushed&affiliation=owner,collaborator", token)
        repos += items
        if len(items) < 100: break
    rows = [{"repo": it["full_name"], "url": it["html_url"], "stars": it["stargazers_count"],
             "desc": (it.get("description") or "")[:300], "lang": it.get("language") or "",
             "license": (it.get("license") or {}).get("spdx_id") or "", "pushed": it.get("pushed_at") or "",
             "created": it.get("created_at") or "", "topics": (it.get("topics") or [])[:6],
             "private": it.get("private", False), "issues": it.get("open_issues_count", 0),
             "fork": it.get("fork", False)} for it in repos]
    return me.get("login", ""), rows


def search(q, token, per_page=30):
    url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode(
        {"q": q, "sort": "stars", "order": "desc", "per_page": per_page})
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "repo-radar"}
    if token:
        headers["Authorization"] = "Bearer " + token
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
                return json.load(r).get("items", [])
        except urllib.error.HTTPError as e:
            if e.code in (403, 429) and attempt < 2:
                log(f"GitHub sınırı, 65 sn bekleniyor ({q})")
                time.sleep(65)
                continue
            if e.code >= 500 and attempt < 2:
                time.sleep(10)
                continue
            raise
        except urllib.error.URLError:
            if attempt < 2:
                time.sleep(10); continue
            raise
    return []


def fill(q, active_only):
    now = datetime.now(timezone.utc)
    q = q.replace("{d30}", (now - timedelta(days=30)).strftime("%Y-%m-%d"))
    if active_only:
        q += " archived:false pushed:>" + (now - timedelta(days=365)).strftime("%Y-%m-%d")
    return q


def hints(r, delta7):
    """Otomatik, dürüst işaretler (insan yorumu değil)."""
    h = []
    pushed = r.get("pushed", "")
    try:
        days = (datetime.now(timezone.utc) - datetime.fromisoformat(pushed.replace("Z", "+00:00"))).days
    except ValueError:
        days = None
    if days is not None:
        if days <= 30: h.append(["ok", "Aktif (son 30 gün)"])
        elif days > 365: h.append(["bad", f"Durgun ({days // 30} aydır güncellenmiyor)"])
        elif days > 180: h.append(["warn", "Yavaşlamış (6+ ay)"])
    lic = r.get("license")
    if not lic:
        h.append(["bad", "Lisans yok: kullanmak yasal olarak riskli"])
    elif lic in ("NOASSERTION",):
        h.append(["warn", "Özel lisans: metnini oku"])
    elif lic.startswith(("AGPL", "GPL")):
        h.append(["warn", f"{lic}: kapalı kaynak üründe dikkat"])
    else:
        h.append(["ok", f"{lic}: serbest lisans"])
    if delta7 is not None and r["stars"] > 0 and delta7 >= max(200, r["stars"] * 0.05):
        h.append(["ok", f"Hızlı yükseliyor (+{delta7:,} / 7 gün)"])
    return h


PROJECTS = os.path.join(BASE, "projects.json")
_live = {"at": 0, "data": {}, "prev_runs": {}}
_live_lock = threading.Lock()


def repo_live(repo, token):
    """Bir reponun anlık durumu. Sadece okur."""
    q = urllib.parse.quote
    out = {"repo": repo, "url": f"https://github.com/{repo}"}
    try:
        info = gh_get(f"/repos/{repo}", token) if token else json.load(urllib.request.urlopen(
            urllib.request.Request(f"https://api.github.com/repos/{repo}", headers={"User-Agent": "repo-radar"}), timeout=30))
    except urllib.error.HTTPError as e:
        out["error"] = "Repo görülemiyor (gizliyse token gerekli)" if e.code in (401, 403, 404) else f"GitHub hatası {e.code}"
        return out
    except Exception as e:
        err(f"{repo} durumu alınamadı: {e}")
        out["error"] = "GitHub'a ulaşılamadı"
        return out
    out.update(pushed=info.get("pushed_at"), private=info.get("private"), branch=info.get("default_branch"))
    def safe(path):
        try: return gh_get(path, token) if token else None
        except Exception: return None
    since = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    cs = safe(f"/repos/{repo}/commits?per_page=100&since={since}") or safe(f"/repos/{repo}/commits?per_page=5") or []
    def cm(c):
        return {"msg": (c["commit"]["message"] or "").split("\n")[0][:140], "date": c["commit"]["author"]["date"],
                "author": (c.get("author") or {}).get("login") or c["commit"]["author"]["name"], "url": c["html_url"]}
    if cs:
        out["commit"] = cm(cs[0])
        out["commits"] = [cm(c) for c in cs[:5]]
        out["commits30"] = len([c for c in cs if c["commit"]["author"]["date"] >= since])
    out["notes"] = release_notes(repo, safe)
    r = safe(f"/repos/{repo}/actions/runs?per_page=1")
    if r and r.get("workflow_runs"):
        w = r["workflow_runs"][0]
        out["build"] = {"name": w.get("name") or w.get("display_title"), "status": w.get("status"), "conclusion": w.get("conclusion"),
                        "date": w.get("updated_at"), "url": w.get("html_url"), "id": w.get("id"), "number": w.get("run_number")}
    prs = safe(f"/repos/{repo}/pulls?state=open&per_page=100")
    if prs is not None: out["prs"] = len(prs)
    iss = safe(f"/repos/{repo}/issues?state=open&per_page=100")
    if iss is not None: out["issues"] = len([i for i in iss if "pull_request" not in i and i.get("title") != NOTES_TITLE])
    ms = safe(f"/repos/{repo}/milestones?state=open&sort=due_on&per_page=1")
    if ms:
        m = ms[0]; tot = m["open_issues"] + m["closed_issues"]
        out["milestone"] = {"title": m["title"], "done": m["closed_issues"], "total": tot,
                            "pct": round(100 * m["closed_issues"] / tot) if tot else 0, "url": m["html_url"]}
    return out


def release_notes(repo, safe):
    """Güncelleme notları: önce GitHub Releases, yoksa CHANGELOG.md'nin başı."""
    rel = safe(f"/repos/{repo}/releases?per_page=3")
    if rel:
        return {"src": "releases", "items": [{"title": r.get("name") or r.get("tag_name") or "", "tag": r.get("tag_name") or "",
                 "date": r.get("published_at") or r.get("created_at"), "url": r.get("html_url"),
                 "body": (r.get("body") or "").strip()[:600]} for r in rel if not r.get("draft")]}
    for name in ("CHANGELOG.md", "changelog.md", "GUNCELLEMELER.md"):
        f = safe(f"/repos/{repo}/contents/{name}")
        if isinstance(f, dict) and f.get("content"):
            import base64
            text = base64.b64decode(f["content"]).decode("utf-8", "replace")
            lines = [l for l in text.splitlines() if l.strip()][:20]
            return {"src": name, "url": f.get("html_url"), "text": "\n".join(lines)[:1500]}
    return None


SITES = os.path.join(DATA, "sites.json")  # site -> son kontroller


def site_check(url, key=""):
    """Canlı siteye bir istek atar: ayakta mı, kaç ms sürdü. Siteye bir şey yazmaz."""
    t0 = time.time()
    body = b""
    try:
        hd = {"User-Agent": "repo-radar (site durumu)"}
        if key:  # gizli sayılar için anahtar: iki yaygın biçimde gönderilir
            hd["Authorization"] = "Bearer " + key
            hd["X-Saglik-Anahtar"] = key
        req = urllib.request.Request(url, headers=hd)
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read(4096)
            code = r.status
    except urllib.error.HTTPError as e:
        code = e.code
    except Exception as e:
        return {"ok": False, "code": None, "ms": None, "at": time.time(), "why": str(getattr(e, "reason", e))[:120]}
    out = {"ok": 200 <= code < 400, "code": code, "ms": round((time.time() - t0) * 1000), "at": time.time()}
    # Sağlık adresi JSON dönerse: {"status": "ok", "aktif_kullanici": 7}
    try: j = json.loads(body.decode("utf-8"))
    except Exception: j = None
    if isinstance(j, dict):
        st = j.get("status")
        if isinstance(st, str) and st.lower() not in ("ok", "healthy", "up"):
            out.update(ok=False, why=f"status: {st[:40]}")
        for k in ("aktif_kullanici", "active_users", "aktif", "online"):
            v = j.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                out["active"] = int(v); break
        sv = j.get("sunucu") or j.get("server")
        if isinstance(sv, dict):
            num = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) else None
            out["server"] = {k: num(sv.get(k)) for k in ("cpu", "ram", "disk", "yuk", "acik_saat")}
    return out


_site_warn = {}


def sites_live(urls, keys=None):
    hist = load_json(SITES, {})
    out = {}
    for url in urls:
        r = site_check(url, (keys or {}).get(url, ""))
        h = hist.get(url, [])
        prev = h[-1] if h else None
        h = (h + [{k: r.get(k) for k in ("ok", "code", "ms", "at", "active")}])[-288:]  # 5 dk'da bir, ~24 saat
        hist[url] = h
        warn = _site_warn.setdefault(url, set())
        for k, lim in (("disk", 90), ("ram", 95), ("cpu", 95)):
            v = (r.get("server") or {}).get(k)
            if v is None: continue
            if v >= lim and k not in warn and config().get("notify", True):
                toast("Repo Radar", f"Sunucu {k.upper()} %{round(v)} dolu ({urllib.parse.urlsplit(url).netloc})"); warn.add(k)
            elif v < lim - 5: warn.discard(k)
        if prev and prev["ok"] != r["ok"] and config().get("notify", True):
            toast("Repo Radar", f"{urllib.parse.urlsplit(url).netloc}: {'tekrar açıldı ✅' if r['ok'] else 'AÇILMIYOR ❌'}")
        down = [x for x in h if not x["ok"]]
        act = [(x["active"], x["at"]) for x in h if isinstance(x.get("active"), int)]
        if act:
            top = max(act)
            r["active_max"], r["active_max_at"] = top[0], top[1]
        out[url] = {**r, "uptime": round(100 * (len(h) - len(down)) / len(h), 1), "checks": len(h),
                    "last_down": down[-1]["at"] if down else None}
    save_json(SITES, hist)
    return out


def clean_site(v):
    v = str(v or "").strip()[:300]
    if not v: return ""
    if not re.match(r"^https?://", v): v = "https://" + v
    p = urllib.parse.urlsplit(v)
    if p.scheme not in ("http", "https") or not p.netloc or " " in v: return None
    return v


def projects_live(force=False):
    with _live_lock:
        if not force and time.time() - _live["at"] < 90:
            return _live["data"]
        token = get_token()
        data = {}
        for pr in load_json(PROJECTS, {}).get("projects", []):
            for repo in pr.get("repos", []):
                if repo not in data:
                    data[repo] = repo_live(repo, token)
        pjs = [p for p in load_json(PROJECTS, {}).get("projects", []) if p.get("site")]
        sites = [p["site"] for p in pjs]
        keys = {p["site"]: p.get("site_key", "") for p in pjs}
        try: data["_sites"] = sites_live(sites, keys) if sites else {}
        except Exception as e: err(f"Site durumu alınamadı: {e}"); data["_sites"] = {}
        # build sonucu değişince bildirim
        for repo, d in data.items():
            if repo == "_sites": continue
            b = d.get("build")
            if not b or b.get("status") != "completed": continue
            prev = _live["prev_runs"].get(repo)
            if prev and prev != b["id"] and config().get("notify", True):
                ok = b.get("conclusion") == "success"
                toast("Repo Radar", f"{repo.split('/')[-1]}: build #{b.get('number')} {'başarılı ✅' if ok else 'BAŞARISIZ ❌'}")
            _live["prev_runs"][repo] = b["id"]
        _live.update(at=time.time(), data=data)
        return data


def project_watcher():
    while True:
        try: projects_live(force=True)
        except Exception as e: err(f"Proje durumu alınamadı: {e}")
        time.sleep(300)


PTYPES = ("web", "game", "app", "other")


def project_add(body):
    import re
    name = str(body.get("name", "")).strip()[:120]
    if not name: return False, "Proje adı boş olamaz."
    repo = str(body.get("repo", "")).strip().rstrip("/")
    repo = re.sub(r"^(https?://)?(www\.)?github\.com/", "", repo)
    if repo.endswith(".git"): repo = repo[:-4]
    if repo:
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo) or any(x.strip(".") == "" for x in repo.split("/")):
            return False, "Repo 'sahip/repo' biçiminde olmalı."
        token = get_token()
        try:
            info = gh_get(f"/repos/{repo}", token) if token else json.load(urllib.request.urlopen(urllib.request.Request(
                f"https://api.github.com/repos/{repo}", headers={"User-Agent": "repo-radar"}), timeout=30))
            repo = info.get("full_name", repo)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404):
                return False, "Repo bulunamadı" + ("" if token else " (gizliyse önce token ekle)") + "."
            return False, f"GitHub hatası {e.code}"
        except Exception:
            return False, "GitHub'a ulaşılamadı."
    site = clean_site(body.get("site"))
    if site is None: return False, "Site adresi geçersiz (örnek: https://celikkapi.com)."
    pj = load_json(PROJECTS, {"projects": []})
    pj.setdefault("projects", [])
    if repo and any(repo.lower() in (r.lower() for r in p.get("repos", [])) for p in pj["projects"]):
        return False, "Bu repo zaten bir projede var."
    pj["projects"].append({"name": name, "status": "Aktif", "progress": 0,
                           "summary": str(body.get("summary", "")).strip()[:500], "next": "",
                           "links": [], "threads": [], "repos": [repo] if repo else []})
    if site: pj["projects"][-1]["site"] = site
    if body.get("type") in PTYPES: pj["projects"][-1]["type"] = body["type"]
    save_json(PROJECTS, pj)
    _live["at"] = 0
    return True, ""


def project_remove(body):
    pj = load_json(PROJECTS, {"projects": []})
    i = body.get("index")
    if not isinstance(i, int) or not 0 <= i < len(pj.get("projects", [])): return False, "Proje bulunamadı."
    if pj["projects"][i].get("name") != body.get("name"): return False, "Liste değişmiş, sayfayı yenile."
    pj["projects"].pop(i)
    save_json(PROJECTS, pj)
    return True, ""


SKILL_CATEGORY = {"id": "skills", "name": "Claude skill'leri",
                  "queries": ["topic:claude-skills", "topic:agent-skills", "topic:claude-code-skills"]}
MIGRATIONS = os.path.join(DATA, "migrations.json")


def migrate():
    """categories.json kullanıcının dosyası, güncellemede ezilmez. Yeni varsayılanları bir kez ekle."""
    done = load_json(MIGRATIONS, {})
    if done.get("skills_category"): return
    path = os.path.join(BASE, "categories.json")
    cfg = load_json(path, None)
    if cfg is None: return
    cats = cfg.setdefault("categories", [])
    if not any(c.get("id") == "skills" for c in cats):
        i = next((k + 1 for k, c in enumerate(cats) if c.get("id") == "ai"), len(cats))
        cats.insert(i, dict(SKILL_CATEGORY))
        with open(path, "w", encoding="utf-8") as f: json.dump(cfg, f, ensure_ascii=False, indent=1)
        log("Claude skill'leri kategorisi eklendi")
    done["skills_category"] = True
    save_json(MIGRATIONS, done)


SCANS = os.path.join(DATA, "scans.json")
_scan_lock = threading.Lock()


def gh_any(path):
    token = get_token()
    if token: return gh_get(path, token)
    with urllib.request.urlopen(urllib.request.Request("https://api.github.com" + path, headers={
            "Accept": "application/vnd.github+json", "User-Agent": "repo-radar"}), timeout=30) as r:
        return json.load(r)


def scan_repo(repo):
    """Reponun dosya ağacına bakarak skill olup olmadığını ve risk işaretlerini çıkarır. İçerik çalıştırmaz."""
    import base64, re
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo) or any(x.strip(".") == "" for x in repo.split("/")):
        return {"error": "Geçersiz repo"}
    with _scan_lock:
        cache = load_json(SCANS, {})
        c = cache.get(repo.lower())
        if c and time.time() - c.get("at", 0) < 7 * 86400: return c
    try:
        info = gh_any(f"/repos/{repo}")
        tree = gh_any(f"/repos/{repo}/git/trees/{urllib.parse.quote(info['default_branch'])}?recursive=1")
    except urllib.error.HTTPError as e:
        return {"error": f"Repo okunamadı (GitHub {e.code})"}
    except Exception:
        return {"error": "GitHub'a ulaşılamadı"}
    if not isinstance(tree, dict): tree = {}
    paths = [t["path"] for t in tree.get("tree", []) if t.get("type") == "blob"]
    low = [p.lower() for p in paths]
    skills = [p.rsplit("/", 1)[0] if "/" in p else "." for p in paths if p.endswith("SKILL.md")]
    out = {"at": time.time(), "repo": info.get("full_name", repo), "skills": len(skills), "skill_dirs": skills[:6],
           "hooks": any(p.endswith("hooks.json") or "/hooks/" in p and p.endswith((".sh", ".js", ".mjs", ".py")) for p in low),
           "mcp": any(p.endswith(".mcp.json") or p == "mcp.json" for p in low),
           "install_script": [p for p in paths if "/" not in p and p.lower().startswith("install") and p.endswith((".sh", ".ps1"))],
           "npm": "package.json" in low, "truncated": tree.get("truncated", False), "plugins": [], "marketplace": ""}
    if ".claude-plugin/marketplace.json" in paths:
        try:
            m = json.loads(base64.b64decode(gh_any(f"/repos/{repo}/contents/.claude-plugin/marketplace.json")["content"]))
            out["marketplace"] = str(m.get("name", ""))[:80]
            out["plugins"] = [str(p.get("name", ""))[:80] for p in m.get("plugins", []) if p.get("name")][:6]
        except Exception:
            out["marketplace"] = "?"
    with _scan_lock:
        cache = load_json(SCANS, {})
        cache[repo.lower()] = out
        save_json(SCANS, cache)
    return out


NOTES_TITLE = "📝 Proje notları"
NOTES_IDX = os.path.join(DATA, "notes_issues.json")  # repo -> issue numarası
_notes = {}  # repo -> {"at": zaman, "data": ...}
_notes_lock = threading.Lock()


def project_repos():
    return {r.lower(): r for pr in load_json(PROJECTS, {}).get("projects", []) for r in pr.get("repos", [])}


def notes_issue(repo, token, create=False):
    """Reponun not issue'sunu bulur (gerekirse açar). Yoksa None."""
    idx = load_json(NOTES_IDX, {})
    n = idx.get(repo)
    if n:
        try:
            it = gh_get(f"/repos/{repo}/issues/{n}", token)
            if it.get("title") == NOTES_TITLE and it.get("state") == "open": return it
        except urllib.error.HTTPError as e:
            if e.code not in (404, 410): raise
    for page in range(1, 4):
        items = gh_get(f"/repos/{repo}/issues?state=open&per_page=100&page={page}", token)
        hit = next((i for i in items if i.get("title") == NOTES_TITLE and "pull_request" not in i), None)
        if hit or len(items) < 100: break
    if not hit and create:
        hit = gh_send("POST", f"/repos/{repo}/issues", token, {"title": NOTES_TITLE,
            "body": "Repo Radar proje notları. Her yorum bir not. Bu issue'yu kapatma; panel notları buradan okur."})
    if hit:
        idx[repo] = hit["number"]; save_json(NOTES_IDX, idx)
    return hit


def notes_get(repo, force=False):
    with _notes_lock:
        c = _notes.get(repo)
        if c and not force and time.time() - c["at"] < 120: return c["data"]
    token = get_token()
    if not token: return {"error": "Notlar için Benim repolarım sekmesinden token ekle."}
    try:
        it = notes_issue(repo, token)
        out = {"issue": None, "notes": []}
        if it:
            out["issue"] = {"number": it["number"], "url": it["html_url"]}
            cnt = it.get("comments", 0)
            last = max(1, -(-cnt // 100))
            cm = gh_get(f"/repos/{repo}/issues/{it['number']}/comments?per_page=100&page={last}", token) if cnt else []
            if len(cm) < 5 and last > 1:
                cm = gh_get(f"/repos/{repo}/issues/{it['number']}/comments?per_page=100&page={last - 1}", token) + cm
            out["notes"] = [{"text": (x.get("body") or "")[:2000], "date": x.get("created_at"), "url": x.get("html_url"),
                             "author": (x.get("user") or {}).get("login", "")} for x in reversed(cm[-5:])]
            out["count"] = cnt
    except urllib.error.HTTPError as e:
        out = {"error": f"Notlar alınamadı (GitHub {e.code})"}
    except Exception as e:
        out = {"error": "Notlar alınamadı (bağlantı)"}
    with _notes_lock:
        _notes[repo] = {"at": time.time(), "data": out}
    return out


def notes_add(repo, text):
    token = get_token()
    if not token: return False, "Önce token ekle."
    try:
        it = notes_issue(repo, token, create=True)
        gh_send("POST", f"/repos/{repo}/issues/{it['number']}/comments", token, {"body": text})
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404):
            return False, "Token'ın yazma izni yok. GitHub'da token ayarından Issues iznini 'Read and write' yap."
        return False, f"GitHub hatası {e.code}"
    except Exception:
        return False, "GitHub'a ulaşılamadı."
    notes_get(repo, force=True)
    return True, ""


KEEP = {"categories.json", "projects.json"}  # kullanıcının dosyaları: güncellemede ezilmez
_upd = {"latest": None, "checked": 0}


def local_version():
    try:
        with open(os.path.join(BASE, "VERSION"), encoding="utf-8") as f: return f.read().strip()
    except OSError: return "0"


def vtuple(v):
    try: return tuple(int(x) for x in v.split("."))
    except ValueError: return (0,)


def check_update():
    repo, token = config().get("update_repo", "ToEzForDarwin/RepoRadar"), get_token()
    if not repo or not token: return None
    try:
        d = gh_get(f"/repos/{repo}/contents/VERSION", token)
        import base64
        v = base64.b64decode(d["content"]).decode().strip()
        _upd.update(latest=v, checked=time.time())
        return v
    except Exception as e:
        err(f"Güncelleme kontrolü başarısız: {e}")
        return None


def newer_version():
    """GitHub'da daha yeni sürüm varsa onun numarası, yoksa None."""
    v = _upd["latest"]
    return v if v and vtuple(v) > vtuple(local_version()) else None


def update_now(source="tepsi"):
    """Tepsideki 'Güncellemeleri denetle': hemen bak, yeni sürüm varsa indir ve yeniden başla."""
    if not get_token():
        toast("Repo Radar", "Güncelleme için GitHub token gerekli (panelde Bağlan)."); return
    if check_update() is None:
        toast("Repo Radar", "Güncelleme kontrol edilemedi. Ayrıntı panelde Sorunlar kutusunda."); return
    v = newer_version()
    if not v:
        toast("Repo Radar", f"Zaten güncelsin (v{local_version()})."); return
    log(f"Güncelleme başlatıldı ({source}): v{local_version()} -> v{v}")
    toast("Repo Radar", f"v{v} indiriliyor, panel birkaç saniye içinde kendini yenileyecek.")
    apply_update()


def update_watcher():
    """Açılışta ve sonra saatte bir yeni sürüme bakar; bulunca bir kez bildirim gösterir."""
    told = None
    while True:
        check_update()
        v = newer_version()
        if v and v != told and config().get("notify", True):
            toast("Repo Radar", f"Yeni sürüm var: v{v}. Tepsi simgesi > Güncellemeleri denetle ile kur.")
            told = v
        time.sleep(3600)


def apply_update():
    try: _apply_update()
    except Exception as e: err(f"Güncelleme indirilemedi: {e}")


def _apply_update():
    import zipfile, io
    repo, token = config().get("update_repo", "ToEzForDarwin/RepoRadar"), get_token()
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/zipball", headers={
        "User-Agent": "repo-radar", "Authorization": "Bearer " + token})
    with urllib.request.urlopen(req, timeout=60) as r:
        z = zipfile.ZipFile(io.BytesIO(r.read()))
    n = 0
    for name in z.namelist():
        rel = name.split("/", 1)[1] if "/" in name else ""
        if not rel or rel.endswith("/") or rel.startswith(("data/", ".")) or "/" in rel or ".." in rel: continue
        if rel in KEEP and os.path.exists(os.path.join(BASE, rel)): continue
        with open(os.path.join(BASE, rel), "wb") as f: f.write(z.read(name))
        n += 1
    log(f"Güncellendi: {n} dosya, yeniden başlatılıyor")
    exe = sys.executable
    args = [a for a in sys.argv[1:] if a not in ("--no-open", "--after-update")]
    subprocess.Popen([exe, os.path.join(BASE, "radar.py"), "--no-open", "--after-update"] + args,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    os._exit(0)


def refresh():
    if not _lock.acquire(blocking=False):
        return False
    status.update(running=True, message="Güncelleniyor...")
    try:
        cfg = config()
        token = get_token()
        gap = 2.2 if token else 6.5  # GitHub arama sınırı: tokensız 10/dk
        top_n = int(cfg.get("top_n", 20))
        prev = load_json(LATEST, {})
        hist = load_json(HISTORY, {})
        today = datetime.now().strftime("%Y-%m-%d")
        cats_out = []
        cats = cfg.get("categories", [])
        total_q = sum(len(c["queries"]) for c in cats)
        done = 0
        for c in cats:
            seen = {}
            for q in c["queries"]:
                done += 1
                status["progress"] = f"{done}/{total_q}: {c['name']}"
                try:
                    items = search(fill(q, c.get("active_only", True)), token)
                except Exception as e:
                    log(f"Sorgu hatası {q}: {e}")
                    items = []
                for it in items:
                    seen[it["full_name"]] = {
                        "repo": it["full_name"], "url": it["html_url"], "stars": it["stargazers_count"],
                        "desc": (it.get("description") or "")[:300], "lang": it.get("language") or "",
                        "license": (it.get("license") or {}).get("spdx_id") or "",
                        "pushed": it.get("pushed_at") or "", "created": it.get("created_at") or "",
                        "topics": (it.get("topics") or [])[:6]}
                time.sleep(gap)
            rows = sorted(seen.values(), key=lambda r: -r["stars"])[:top_n]
            if not rows:  # sorgu başarısızsa eski listeyi koru
                rows = next((pc["rows"] for pc in prev.get("categories", []) if pc["id"] == c["id"]), [])
            cats_out.append({"id": c["id"], "name": c["name"], "rows": rows})
        if not any(c["rows"] for c in cats_out):
            status["message"] = "Güncelleme başarısız (internet veya GitHub sınırı). Eski veri gösteriliyor."
            err(status["message"])
            return False
        # geçmiş ve 7 günlük değişim
        cutoff = (datetime.now() - timedelta(days=60)).strftime("%Y-%m-%d")
        for c in cats_out:
            for r in c["rows"]:
                h = hist.setdefault(r["repo"], {})
                h[today] = r["stars"]
        for k in list(hist):
            hist[k] = {d: s for d, s in hist[k].items() if d >= cutoff}
            if not hist[k]: del hist[k]
        week_ago = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
        for c in cats_out:
            for r in c["rows"]:
                past = [d for d in hist.get(r["repo"], {}) if d <= week_ago]
                older = sorted(hist.get(r["repo"], {}))
                base = hist[r["repo"]][max(past)] if past else (hist[r["repo"]][older[0]] if older and older[0] != today else None)
                r["delta7"] = r["stars"] - base if base is not None else None
                r["delta_since"] = (max(past) if past else (older[0] if older and older[0] != today else None))
                r["hints"] = hints(r, r["delta7"])
        # yeni girenler
        prev_sets = {c["id"]: {r["repo"] for r in c.get("rows", [])} for c in prev.get("categories", [])}
        news = []
        for c in cats_out:
            if c["id"] in prev_sets:
                for r in c["rows"]:
                    if r["repo"] not in prev_sets[c["id"]]:
                        r["new"] = True
                        news.append((c["name"], r))
        mine, login = None, ""
        if token:
            status["progress"] = "Kendi repoların"
            try:
                login, rows = fetch_mine(token)
                old = {r["repo"]: r["stars"] for r in (prev.get("mine") or {}).get("rows", [])}
                for r in rows:
                    r["delta_prev"] = r["stars"] - old[r["repo"]] if r["repo"] in old else None
                mine = {"id": "benim", "name": "Benim repolarım", "login": login, "rows": rows}
                gained = [r for r in rows if (r["delta_prev"] or 0) > 0]
                if gained and cfg.get("notify", True):
                    g = max(gained, key=lambda r: r["delta_prev"])
                    toast("Repo Radar", f"Repon {g['repo']} +{g['delta_prev']} yıldız aldı (★ {g['stars']:,})")
            except Exception as e:
                err(f"Kendi repoların alınamadı: {e}")
                mine = prev.get("mine")
        out = {"updated": datetime.now().isoformat(timespec="seconds"), "categories": cats_out, "mine": mine}
        save_json(LATEST, out)
        save_json(HISTORY, hist)
        status["message"] = f"Güncellendi: {datetime.now():%d.%m %H:%M}"
        log(f"Güncellendi, {len(news)} yeni giriş")
        if news and cfg.get("notify", True):
            first = news[0]
            more = f" (+{len(news) - 1} başka)" if len(news) > 1 else ""
            toast("Repo Radar", f"{first[0]}: {first[1]['repo']} listeye girdi (★ {first[1]['stars']:,}){more}")
        return True
    finally:
        status.update(running=False, progress="")
        _lock.release()


def toast(title, text):
    if os.name != "nt":
        log(f"[bildirim] {title}: {text}")
        return
    esc = lambda s: (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                     .replace('"', "&quot;").replace("'", "''"))
    ps = ("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
          "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null;"
          f"$x = New-Object Windows.Data.Xml.Dom.XmlDocument; $x.LoadXml('<toast><visual><binding template=\"ToastGeneric\"><text>{esc(title)}</text><text>{esc(text)}</text></binding></visual></toast>');"
          "$app='{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe';"
          "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($x))")
    try:
        subprocess.run(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                       timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as e:
        err(f"Bildirim gösterilemedi: {e}")


def scheduler():
    while True:
        hours = float(config().get("refresh_hours", 6))
        last = load_json(LATEST, {}).get("updated")
        age = (datetime.now() - datetime.fromisoformat(last)).total_seconds() / 3600 if last else 1e9
        if age >= hours:
            try: refresh()
            except Exception as e: err(f"Güncelleme hatası: {e}")
        time.sleep(300)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, code, body, ctype):
        b = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def local_only(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        if host not in ("127.0.0.1", "localhost"):
            self.send(403, "yasak", "text/plain"); return False
        return True

    def do_GET(self):
        try:
            self._get()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass  # pencere yenilenince/kapanınca tarayıcı bağlantıyı keser; zararsız
        except Exception:
            import traceback
            log("Sayfa hatası " + self.path + ": " + traceback.format_exc())
            err("Sayfa hatası " + self.path.split("?")[0] + ": " + traceback.format_exc().strip().splitlines()[-1])
            try: self.send(500, "Repo Radar hata verdi. Ayrıntı: data\\radar.log", "text/plain; charset=utf-8")
            except Exception: pass

    def _get(self):
        if not self.local_only(): return
        if self.path in ("/", "/index.html"):
            with open(os.path.join(BASE, "index.html"), encoding="utf-8") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        if self.path == "/api/data":
            d = load_json(LATEST, {"categories": []})
            d["notes"] = load_json(os.path.join(BASE, "notes.json"), {}).get("notes", {})
            d["status"] = status
            d["has_token"] = bool(get_token())
            d["version"] = local_version()
            d["update"] = newer_version()
            pj = load_json(PROJECTS, {})
            for p in pj.get("projects", []):  # anahtar sayfaya gönderilmez
                if p.pop("site_key", None): p["has_site_key"] = True
            d["projects"] = pj
            d["errors"] = _errors
            return self.send(200, json.dumps(d, ensure_ascii=False), "application/json; charset=utf-8")
        if self.path.startswith("/api/projects"):
            return self.send(200, json.dumps({"live": projects_live(force="force" in self.path),
                                              "at": datetime.fromtimestamp(_live["at"]).isoformat(timespec="seconds"),
                                              "errors": _errors},
                                             ensure_ascii=False), "application/json; charset=utf-8")
        if self.path.startswith("/api/scan?"):
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            return self.send(200, json.dumps(scan_repo((qs.get("repo") or [""])[0]), ensure_ascii=False),
                             "application/json; charset=utf-8")
        if self.path.startswith("/api/notes?"):
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            repo = project_repos().get((qs.get("repo") or [""])[0].lower())
            if not repo: return self.send(404, "{}", "application/json")
            return self.send(200, json.dumps(notes_get(repo, force="force" in qs), ensure_ascii=False),
                             "application/json; charset=utf-8")
        if self.path == "/api/status":
            return self.send(200, json.dumps({**status, "errors": _errors, "version": local_version(), "update": newer_version()}, ensure_ascii=False), "application/json; charset=utf-8")
        self.send(404, "yok", "text/plain")

    def do_POST(self):
        if not self.local_only(): return
        if self.path == "/api/token" and self.headers.get("X-Radar") == "1":
            try:
                n = int(self.headers.get("Content-Length") or 0)
                token = json.loads(self.rfile.read(min(n, 10000)) or b"{}").get("token", "").strip()
                if not token:
                    if os.path.exists(TOKEN_FILE): os.remove(TOKEN_FILE)
                    return self.send(200, json.dumps({"ok": True, "login": ""}), "application/json")
                login = gh_get("/user", token).get("login", "")
                with open(TOKEN_FILE, "w", encoding="utf-8") as f:
                    f.write(token)
                threading.Thread(target=refresh, daemon=True).start()
                return self.send(200, json.dumps({"ok": True, "login": login}), "application/json")
            except Exception as e:
                return self.send(400, json.dumps({"ok": False, "error": "Token geçersiz veya GitHub'a ulaşılamadı."}, ensure_ascii=False), "application/json")
        if self.path == "/api/project-edit" and self.headers.get("X-Radar") == "1":
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(min(n, 20000)) or b"{}")
            pj = load_json(PROJECTS, {"projects": []})
            i = body.get("index")
            if not isinstance(i, int) or not 0 <= i < len(pj["projects"]):
                return self.send(400, "{}", "application/json")
            if "site" in body:
                site = clean_site(body["site"])
                if site is None:
                    return self.send(400, json.dumps({"ok": False, "error": "Site adresi geçersiz."}, ensure_ascii=False), "application/json")
                if site: pj["projects"][i]["site"] = site
                else: pj["projects"][i].pop("site", None)
            if "site_key" in body:
                k = str(body["site_key"] or "").strip()[:200]
                if k == "-": pj["projects"][i].pop("site_key", None)
                elif k: pj["projects"][i]["site_key"] = k
                _live["at"] = 0
                _live["at"] = 0
            if body.get("type") in PTYPES: pj["projects"][i]["type"] = body["type"]
            for k in ("status", "next", "progress"):
                if k in body:
                    v = body[k]
                    if k == "progress":
                        try: v = max(0, min(100, int(v)))
                        except (TypeError, ValueError): continue
                    else:
                        v = str(v)[:500]
                    pj["projects"][i][k] = v
            save_json(PROJECTS, pj)
            return self.send(200, json.dumps({"ok": True}), "application/json")
        if self.path in ("/api/project-add", "/api/project-remove") and self.headers.get("X-Radar") == "1":
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(min(n, 20000)) or b"{}")
            ok, msg = (project_add if self.path.endswith("add") else project_remove)(body)
            return self.send(200 if ok else 400, json.dumps({"ok": ok, "error": msg}, ensure_ascii=False),
                             "application/json; charset=utf-8")
        if self.path == "/api/errors-clear" and self.headers.get("X-Radar") == "1":
            _errors.clear()
            return self.send(200, "{}", "application/json")
        if self.path == "/api/note" and self.headers.get("X-Radar") == "1":
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(min(n, 20000)) or b"{}")
            repo = project_repos().get(str(body.get("repo", "")).lower())
            text = str(body.get("text", "")).strip()[:5000]
            if not repo or not text: return self.send(400, "{}", "application/json")
            ok, err = notes_add(repo, text)
            return self.send(200 if ok else 400, json.dumps({"ok": ok, "error": err}, ensure_ascii=False),
                             "application/json; charset=utf-8")
        if self.path == "/api/update" and self.headers.get("X-Radar") == "1":
            self.send(202, "{}", "application/json")
            threading.Timer(0.5, apply_update).start()
            return
        if self.path == "/api/refresh" and self.headers.get("X-Radar") == "1":
            threading.Thread(target=refresh, daemon=True).start()
            return self.send(202, "{}", "application/json")
        self.send(404, "yok", "text/plain")


def screen_area():
    """Windows'ta görev çubuğu hariç ekran alanı (sol, üst, sağ, alt)."""
    if os.name != "nt":
        return (0, 0, 1920, 1040)
    import ctypes, ctypes.wintypes
    r = ctypes.wintypes.RECT()
    ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(r), 0)  # SPI_GETWORKAREA
    return (r.left, r.top, r.right, r.bottom)


def open_window(port):
    url = f"http://127.0.0.1:{port}/"
    w = int(config().get("widget_width", 440))
    left, top, right, bottom = screen_area()
    prof = os.path.join(DATA, "edge-profile")  # ayrı profil: konum/boyut her seferinde uygulanır
    for exe in ("msedge", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        path = shutil.which(exe) or (exe if os.path.exists(exe) else None)
        if path:
            subprocess.Popen([path, f"--app={url}", f"--user-data-dir={prof}", "--no-first-run",
                              f"--window-size={w},{bottom - top}", f"--window-position={right - w},{top}"])
            return
    webbrowser.open(url)


def make_icon_image():
    from PIL import Image, ImageDraw
    s = 64
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, s - 2, s - 2), fill=(47, 111, 222, 255))
    for r in (22, 14):
        d.ellipse((s/2 - r, s/2 - r, s/2 + r, s/2 + r), outline=(255, 255, 255, 230), width=3)
    d.line((s/2, s/2, s/2 + 20, s/2 - 16), fill=(255, 255, 255, 255), width=4)
    d.ellipse((s/2 - 4, s/2 - 4, s/2 + 4, s/2 + 4), fill=(255, 255, 255, 255))
    return img


def run_tray(port, server):
    """Bildirim alanı simgesi. pystray yoksa False döner."""
    try:
        import pystray
        img = make_icon_image()
    except Exception as e:
        log(f"Bildirim alanı simgesi yok ({e}). 'pip install pystray pillow' ile eklenir.")
        return False

    def quit_app(icon, item):
        icon.stop()
        threading.Thread(target=server.shutdown, daemon=True).start()

    menu = pystray.Menu(
        pystray.MenuItem("Repo Radar'ı aç", lambda i, it: open_window(port), default=True),
        pystray.MenuItem("Şimdi yenile", lambda i, it: threading.Thread(target=refresh, daemon=True).start()),
        pystray.MenuItem("Güncellemeleri denetle", lambda i, it: threading.Thread(target=update_now, daemon=True).start()),
        pystray.MenuItem("Çıkış", quit_app))
    pystray.Icon("RepoRadar", img, "Repo Radar", menu).run()
    return True


def is_ours(port):
    """O portta gerçekten Repo Radar mı çalışıyor?"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=3) as r:
            return "running" in json.load(r)
    except Exception:
        return False


def main():
    cfg = config()
    base_port = int(cfg.get("port", 8765))
    try: migrate()
    except Exception as e: err(f"Ayar güncellemesi yapılamadı: {e}")
    if "--once" in sys.argv:
        refresh(); return
    if "--after-update" in sys.argv:
        time.sleep(3)  # eski sürümün kapanmasını bekle
    server, port = None, None
    for p in range(base_port, base_port + 15):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            port = p
            break
        except OSError:
            if is_ours(p):  # zaten çalışıyor: sadece pencereyi aç
                if "--no-open" not in sys.argv: open_window(p)
                return
            log(f"Port {p} başka bir program tarafından kullanılıyor, sonrakine geçiliyor")
    if server is None:
        log("Boş port bulunamadı"); return
    threading.Thread(target=scheduler, daemon=True).start()
    threading.Thread(target=project_watcher, daemon=True).start()
    threading.Thread(target=update_watcher, daemon=True).start()
    if "--no-open" not in sys.argv:
        threading.Timer(0.8, open_window, args=[port]).start()
    log(f"Repo Radar çalışıyor: http://127.0.0.1:{port}/")
    if "--no-tray" in sys.argv:
        server.serve_forever(); return
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    if not run_tray(port, server):
        t.join()


if __name__ == "__main__":
    main()
