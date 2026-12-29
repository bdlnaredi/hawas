"""Hawas: catalogue and organiser for a folder of your own video files. Standard library only."""
import base64
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import details
import parser as names

HERE = os.path.dirname(os.path.abspath(__file__))
MEDIA = os.environ.get("HAWAS_MEDIA", "/media")
CONFIG = os.environ.get("HAWAS_CONFIG", "/config")
PORT = int(os.environ.get("HAWAS_PORT", "2707"))
SCAN_MINUTES = int(os.environ.get("HAWAS_SCAN_MINUTES", "30"))
SETTLE = int(os.environ.get("HAWAS_SETTLE", "60"))  # ignore files still being copied
EXT = {".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v", ".ts", ".wmv", ".flv", ".mpg", ".mpeg", ".3gp"}
SESSION_DAYS = 60
STATIC = {"/": "index.html", "/app.js": "app.js", "/style.css": "style.css", "/icon.svg": "icon.svg"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, expires REAL);
CREATE TABLE IF NOT EXISTS platforms(name TEXT PRIMARY KEY, status TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS series(id INTEGER PRIMARY KEY, title TEXT, platform TEXT DEFAULT '',
  year TEXT DEFAULT '', actors TEXT DEFAULT '', notes TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS aliases(key TEXT PRIMARY KEY, series_id INTEGER REFERENCES series ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY, path TEXT UNIQUE, size INTEGER, mtime REAL,
  duration REAL, height INTEGER, title TEXT, tkey TEXT, platform TEXT,
  season INTEGER, part INTEGER, episode INTEGER,
  series_id INTEGER REFERENCES series ON DELETE SET NULL,
  suggest_id INTEGER, state TEXT, reason TEXT, gone INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS progress(file_id INTEGER PRIMARY KEY REFERENCES files ON DELETE CASCADE,
  pos REAL, dur REAL, done INTEGER, updated REAL);
"""


EXTRA = {"plot": "TEXT DEFAULT ''", "director": "TEXT DEFAULT ''", "genres": "TEXT DEFAULT ''",
         "season_eps": "TEXT DEFAULT '{}'", "tmdb_id": "INTEGER", "looked": "REAL DEFAULT 0", "poster": "INTEGER DEFAULT 0"}
TEXT_FIELDS = ("platform", "year", "actors", "director", "genres", "plot", "notes")


def db():
    c = sqlite3.connect(os.path.join(CONFIG, "hawas.db"), timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c


def init():
    os.makedirs(CONFIG, exist_ok=True)
    c = db()
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript(SCHEMA)
    if not meta(c, "seeded"):
        with open(os.path.join(HERE, "seed.json"), encoding="utf-8") as f:
            seed = json.load(f)
        c.executemany("INSERT OR IGNORE INTO platforms VALUES(?,?,?)", seed["platforms"])
        for title, platform, year, actors, notes, aliases in seed["series"]:
            sid = add_series(c, title, platform, year, actors, notes)
            for a in aliases:
                c.execute("INSERT OR IGNORE INTO aliases VALUES(?,?)", (names.key(a), sid))
        set_meta(c, "seeded", "1")
    have = {r["name"] for r in c.execute("PRAGMA table_info(series)")}
    for col, kind in EXTRA.items():
        if col not in have:
            c.execute(f"ALTER TABLE series ADD COLUMN {col} {kind}")
    if not meta(c, "details1"):
        add_known_details(c)
        set_meta(c, "details1", "1")
    c.commit()
    c.close()


def add_known_details(c):
    """Fills blanks and replaces the first version's placeholder text. Your own edits are kept."""
    with open(os.path.join(HERE, "seed_details.json"), encoding="utf-8") as f:
        d = json.load(f)
    for title, new in d["series"].items():
        s = c.execute("SELECT s.* FROM series s JOIN aliases a ON a.series_id=s.id WHERE a.key=?",
                      (names.key(title),)).fetchone()
        if s:
            fill(c, s, new, d["replace"])


def fill(c, s, new, replace=()):
    for f in TEXT_FIELDS:
        if new.get(f) and (not s[f] or s[f] in replace):
            c.execute(f"UPDATE series SET {f}=? WHERE id=?", (new[f][:1000], s["id"]))
    if new.get("season_eps") and s["season_eps"] in ("{}", "", None):
        c.execute("UPDATE series SET season_eps=? WHERE id=?", (json.dumps(new["season_eps"]), s["id"]))
    if new.get("platform"):
        c.execute("INSERT OR IGNORE INTO platforms VALUES(?,'unknown','')", (new["platform"],))


def meta(c, k):
    r = c.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    return r and r[0]


def set_meta(c, k, v):
    c.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (k, v))


def add_series(c, title, platform="", year="", actors="", notes=""):
    sid = c.execute("INSERT INTO series(title,platform,year,actors,notes) VALUES(?,?,?,?,?)",
                    (title, platform, year, actors, notes)).lastrowid
    c.execute("INSERT OR IGNORE INTO aliases VALUES(?,?)", (names.key(title), sid))
    return sid


# ---------- scanning ----------
scan_lock = threading.Lock()
scan_state = {"running": False, "message": "Not scanned yet", "at": 0}


def probe(path):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "stream=height:format=duration", "-of", "json", path],
                             capture_output=True, timeout=40).stdout
        d = json.loads(out or b"{}")
        return (float(d.get("format", {}).get("duration") or 0),
                int((d.get("streams") or [{}])[0].get("height") or 0))
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0.0, 0


def match(c, p):
    """Returns (series_id, suggest_id, state, reason). Uncertain files go to review, never guessed."""
    k = names.key(p["title"])
    if not k:
        return None, None, "review", "No series name in the file name"
    row = c.execute("SELECT s.id, s.platform FROM aliases a JOIN series s ON s.id=a.series_id WHERE a.key=?",
                    (k,)).fetchone()
    if row:
        if p["platform"] and row["platform"] and names.key(p["platform"]) != names.key(row["platform"]):
            return None, row["id"], "review", f"Same name, but the file says {p['platform']}"
        if p["episode"] is None:
            return None, row["id"], "review", "No episode number found"
        return row["id"], None, "ok", ""
    best, score = None, 0
    for a in c.execute("SELECT key, series_id FROM aliases"):
        r = names.similar(k, a["key"])
        if r > score:
            best, score = a["series_id"], r
    if score >= 0.78:
        return None, best, "review", "Name is close, but not the same"
    if p["episode"] is None:
        return None, None, "review", "No episode number found"
    return add_series(c, p["title"].title() if p["title"].islower() else p["title"], p["platform"] or ""), None, "ok", ""


def scan():
    if not scan_lock.acquire(blocking=False):
        return
    scan_state.update(running=True, message="Looking for video files")
    c = db()
    try:
        if not os.path.isdir(MEDIA):
            scan_state["message"] = "The media folder isn't connected. Check the container's media path."
            return
        found = {}
        for root, dirs, files in os.walk(MEDIA):
            dirs[:] = sorted(d for d in dirs if not d.startswith((".", "@")))
            for f in sorted(files):
                if os.path.splitext(f)[1].lower() in EXT and not f.startswith("."):
                    full = os.path.join(root, f)
                    try:
                        st = os.stat(full)
                    except OSError:
                        continue
                    found[os.path.relpath(full, MEDIA)] = st
        known = {r["path"]: r for r in c.execute("SELECT * FROM files")}
        if not found and any(not r["gone"] for r in known.values()):
            scan_state["message"] = "The media folder is empty, so nothing was changed. Is the drive mounted?"
            return
        plats = [r[0] for r in c.execute("SELECT name FROM platforms")]
        new = waiting = 0
        for i, (path, st) in enumerate(found.items(), 1):
            old = known.get(path)
            if old and old["size"] == st.st_size and abs(old["mtime"] - st.st_mtime) < 1:
                if old["gone"]:
                    c.execute("UPDATE files SET gone=0 WHERE id=?", (old["id"],))
                    c.commit()
                continue
            if time.time() - st.st_mtime < SETTLE:
                waiting += 1
                continue
            scan_state["message"] = f"Reading {i} of {len(found)}"
            dur, height = probe(os.path.join(MEDIA, path))
            if old:
                c.execute("UPDATE files SET size=?,mtime=?,duration=?,height=?,gone=0 WHERE id=?",
                          (st.st_size, st.st_mtime, dur, height, old["id"]))
            else:
                p = names.parse(path, plats)
                sid, sug, state, why = match(c, p)
                c.execute("""INSERT INTO files(path,size,mtime,duration,height,title,tkey,platform,season,part,
                    episode,series_id,suggest_id,state,reason) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                          (path, st.st_size, st.st_mtime, dur, height, p["title"], names.key(p["title"]),
                           p["platform"], p["season"], p["part"], p["episode"], sid, sug, state, why))
                new += 1
            c.commit()
        for path, r in known.items():
            if path not in found and not r["gone"]:
                c.execute("UPDATE files SET gone=1 WHERE id=?", (r["id"],))
        c.commit()
        scan_state["message"] = f"{len(found)} files, {new} new" + (f", {waiting} still copying" if waiting else "")
    except Exception as e:  # keep the server alive and show the problem in the app
        c.rollback()
        scan_state["message"] = f"Scan stopped: {e}"
        print("scan error:", repr(e), flush=True)
    finally:
        c.close()
        scan_state.update(running=False, at=time.time())
        scan_lock.release()


def scan_loop():
    while True:
        scan()
        c = db()
        ready = bool(tmdb_key(c))
        c.close()
        if ready:
            fill_all()
        if SCAN_MINUTES <= 0:
            return
        time.sleep(SCAN_MINUTES * 60)


# ---------- details and posters ----------
fill_lock = threading.Lock()
fill_state = {"running": False, "message": ""}


def tmdb_key(c):
    return os.environ.get("HAWAS_TMDB_KEY", "").strip() or meta(c, "tmdb_key") or ""


def poster_path(sid):
    return os.path.join(CONFIG, "posters", f"{int(sid)}.img")


def save_poster(c, sid, data):
    if data[:3] != b"\xff\xd8\xff" and data[:8] != b"\x89PNG\r\n\x1a\n":
        raise Bad("Use a JPG or PNG picture")
    if not c.execute("SELECT 1 FROM series WHERE id=?", (sid,)).fetchone():
        raise Bad("That series is no longer here", 404)
    os.makedirs(os.path.dirname(poster_path(sid)), exist_ok=True)
    tmp = poster_path(sid) + ".new"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, poster_path(sid))
    c.execute("UPDATE series SET poster=? WHERE id=?", (int(time.time() * 1000), sid))


def apply_details(c, s, d, new_poster=True):
    fill(c, s, d)
    c.execute("UPDATE series SET tmdb_id=?, looked=? WHERE id=?", (d["tmdb_id"], time.time(), s["id"]))
    if d["poster"] and (new_poster or not s["poster"]):
        try:
            save_poster(c, s["id"], details.poster(d["poster"]))
        except (details.LookupFailed, Bad) as e:
            print("poster:", s["title"], e, flush=True)


def fill_all(again=False):
    """Looks up series that have no TMDB match yet. Unclear names are left for you to choose."""
    if not fill_lock.acquire(blocking=False):
        return
    fill_state.update(running=True, message="Looking up details")
    c = db()
    try:
        key = tmdb_key(c)
        if not key:
            fill_state["message"] = "Add your TMDB key first"
            return
        todo = c.execute("SELECT * FROM series WHERE tmdb_id IS NULL" + ("" if again else " AND looked=0")
                         + " ORDER BY title").fetchall()
        found = 0
        for i, s in enumerate(todo, 1):
            fill_state["message"] = f"Looking up {i} of {len(todo)}"
            hit = details.sure_match(details.search(key, s["title"]), s["title"], s["year"] or "")
            if hit:
                apply_details(c, s, details.fetch(key, hit["tmdb_id"]), new_poster=False)
                found += 1
            else:
                c.execute("UPDATE series SET looked=? WHERE id=?", (time.time(), s["id"]))
            c.commit()
            time.sleep(0.1)
        fill_state["message"] = f"Matched {found} of {len(todo)} series"
    except details.LookupFailed as e:
        c.rollback()
        fill_state["message"] = str(e)
    except Exception as e:
        c.rollback()
        fill_state["message"] = "The lookup stopped. Check the container log."
        print("details error:", repr(e), flush=True)
    finally:
        c.close()
        fill_state["running"] = False
        fill_lock.release()


# ---------- views ----------
def episodes(c, sid=None):
    """One entry per episode (best copy first), in playing order."""
    q = """SELECT f.*, p.pos, p.done, p.updated FROM files f LEFT JOIN progress p ON p.file_id=f.id
           WHERE f.state='ok' AND f.gone=0 AND f.series_id IS NOT NULL"""
    rows = c.execute(q + (" AND f.series_id=?" if sid else ""), (sid,) if sid else ()).fetchall()
    groups = {}
    for r in rows:
        k = (r["series_id"], r["season"] or 1, r["part"] or 0, r["episode"] or 0)
        groups.setdefault(k, []).append(r)
    out = []
    for k in sorted(groups):
        copies = sorted(groups[k], key=lambda r: (r["height"] or 0, r["size"]), reverse=True)
        b = copies[0]
        seen = max(copies, key=lambda r: r["updated"] or 0)
        out.append({"id": b["id"], "series_id": k[0], "season": k[1], "part": k[2], "episode": k[3],
                    "duration": b["duration"], "height": b["height"], "size": b["size"], "file": b["path"],
                    "pos": seen["pos"] or 0, "done": bool(seen["done"]), "updated": seen["updated"] or 0,
                    "copies": [{"id": r["id"], "file": r["path"], "height": r["height"], "size": r["size"]}
                               for r in copies]})
    return out


def missing(s, eps):
    if not eps:
        return []
    return names.gaps(((e["season"], e["part"], e["episode"]) for e in eps), json.loads(s["season_eps"] or "{}"))


def library(c):
    eps = {}
    for e in episodes(c):
        eps.setdefault(e["series_id"], []).append(e)
    series, cont = [], []
    for s in c.execute("SELECT * FROM series ORDER BY title COLLATE NOCASE"):
        mine = eps.get(s["id"], [])
        series.append({**dict(s), "episodes": len(mine),
                       "seasons": len({e["season"] for e in mine}),
                       "missing": len(missing(s, mine)),
                       "duplicates": sum(len(e["copies"]) - 1 for e in mine)})
        watched = [i for i, e in enumerate(mine) if e["updated"]]
        if watched:
            i = max(watched, key=lambda i: mine[i]["updated"])
            when = mine[i]["updated"]
            if mine[i]["done"]:
                i += 1
            if i < len(mine):
                cont.append({**mine[i], "title": s["title"], "when": when})
    return {"series": series, "continue": sorted(cont, key=lambda e: -e["when"])[:12],
            "platforms": [dict(r) for r in c.execute("SELECT * FROM platforms ORDER BY name COLLATE NOCASE")],
            "review": c.execute("SELECT COUNT(*) FROM files WHERE state='review' AND gone=0").fetchone()[0],
            "scan": scan_state, "fill": fill_state, "tmdb": bool(tmdb_key(c))}


class Bad(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


def num(v, name):
    if v in (None, ""):
        return None
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise Bad(f"{name} must be a number")
    if not 0 <= n <= 999:
        raise Bad(f"{name} must be between 0 and 999")
    return n


def text(d, k, limit=300):
    return str(d.get(k) or "").strip()[:limit]


def hash_pw(pw, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + ":" + hashlib.scrypt(pw.encode(), salt=salt.encode(), n=16384, r=8, p=1).hex()


failures = []


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 120

    def log_message(self, *a):
        pass

    def send(self, code, body=b"", ctype="application/json", headers=()):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Robots-Tag", "noindex")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        self.send_header("Cache-Control", "no-cache")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def token(self):
        try:
            m = SimpleCookie(self.headers.get("Cookie", "")).get("hawas")
        except Exception:
            return ""
        return hashlib.sha256(m.value.encode()).hexdigest() if m else ""

    def authed(self, c):
        return bool(c.execute("SELECT 1 FROM sessions WHERE token=? AND expires>?",
                              (self.token(), time.time())).fetchone())

    def login(self, c):
        t = secrets.token_urlsafe(32)
        c.execute("DELETE FROM sessions WHERE expires<?", (time.time(),))
        c.execute("INSERT INTO sessions VALUES(?,?)",
                  (hashlib.sha256(t.encode()).hexdigest(), time.time() + SESSION_DAYS * 86400))
        c.commit()
        self.send(200, {"ok": True}, headers=[(
            "Set-Cookie", f"hawas={t}; HttpOnly; SameSite=Lax; Path=/; Max-Age={SESSION_DAYS * 86400}")])

    def do_GET(self):
        self.route(self.get)

    do_HEAD = do_GET

    def do_POST(self):
        self.route(self.post)

    def route(self, fn):
        c = db()
        try:
            fn(c, urlparse(self.path))
        except Bad as e:
            self.send(e.code, {"error": str(e)})
        except details.LookupFailed as e:
            self.send(502, {"error": str(e)})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        except Exception as e:
            print("error:", self.path, repr(e), flush=True)
            self.close_connection = True
            try:
                self.send(500, {"error": "Something went wrong. Check the container log."})
            except OSError:
                pass
        finally:
            c.close()

    def get(self, c, u):
        if u.path in STATIC:
            f = STATIC[u.path]
            with open(os.path.join(HERE, "static", f), "rb") as fh:
                return self.send(200, fh.read(), (mimetypes.guess_type(f)[0] or "text/plain") + "; charset=utf-8")
        if u.path == "/api/status":
            return self.send(200, {"setup": not meta(c, "password"), "in": self.authed(c)})
        if not self.authed(c):
            raise Bad("Please sign in", 401)
        if u.path == "/api/library":
            return self.send(200, library(c))
        if u.path == "/api/review":
            return self.send(200, [dict(r) for r in c.execute(
                "SELECT * FROM files WHERE state IN ('review','ignored') AND gone=0 ORDER BY state DESC, path")])
        m = re.fullmatch(r"/api/series/(\d+)", u.path)
        if m:
            s = c.execute("SELECT * FROM series WHERE id=?", (m[1],)).fetchone()
            if not s:
                raise Bad("That series is no longer here", 404)
            eps = episodes(c, int(m[1]))
            p = c.execute("SELECT * FROM platforms WHERE name=?", (s["platform"],)).fetchone()
            return self.send(200, {**dict(s), "episodes": eps, "platform_info": dict(p) if p else None,
                                   "missing": missing(s, eps)})
        m = re.fullmatch(r"/poster/(\d+)", u.path)
        if m:
            try:
                with open(poster_path(m[1]), "rb") as f:
                    data = f.read()
            except OSError:
                raise Bad("No poster", 404)
            return self.send(200, data, "image/png" if data[:4] == b"\x89PNG" else "image/jpeg")
        m = re.fullmatch(r"/(video|convert)/(\d+)", u.path)
        if m:
            r = c.execute("SELECT path FROM files WHERE id=? AND gone=0", (m[2],)).fetchone()
            path = r and os.path.join(MEDIA, r["path"])
            if not path or not os.path.isfile(path):
                raise Bad("That file is no longer in the folder", 404)
            c.close()  # don't hold the database during a long stream
            return self.stream(path) if m[1] == "video" else self.convert(path, parse_qs(u.query))
        raise Bad("Not found", 404)

    def stream(self, path):
        size = os.path.getsize(path)
        start, end, code = 0, size - 1, 200
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", "").strip())
        if m and (m[1] or m[2]):
            if m[1]:
                start, end = int(m[1]), min(int(m[2] or end), end)
            else:
                start = max(0, size - int(m[2]))
            if start > end:
                return self.send(416, b"", headers=[("Content-Range", f"bytes */{size}")])
            code = 206
        self.send_response(code)
        # Chrome plays most mkv files when they are labelled as webm-family video
        ctype = {".mkv": "video/webm", ".m4v": "video/mp4", ".mov": "video/mp4"}.get(
            os.path.splitext(path)[1].lower()) or mimetypes.guess_type(path)[0] or "video/mp4"
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(1 << 18, left))
                if not chunk:
                    self.close_connection = True
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def convert(self, path, q):
        try:
            at = max(0.0, float(q.get("t", ["0"])[0]))
        except ValueError:
            raise Bad("Bad start time")
        if not at < 1e6:
            raise Bad("Bad start time")
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command == "HEAD":
            return
        p = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-nostdin", "-ss", str(at), "-i", path, "-map", "0:v:0", "-map", "0:a:0?",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
             "-vf", "scale=-2:'2*trunc(min(720,ih)/2)'", "-c:a", "aac", "-ac", "2",
             "-movflags", "frag_keyframe+empty_moov+default_base_moof", "-f", "mp4", "pipe:1"],
            stdout=subprocess.PIPE)
        try:
            shutil.copyfileobj(p.stdout, self.wfile, 1 << 16)
        finally:
            p.kill()
            p.stdout.close()
            p.wait()

    def post(self, c, u):
        n = int(self.headers.get("Content-Length") or 0)
        if n > (3_000_000 if u.path == "/api/poster" else 100_000):
            self.close_connection = True
            raise Bad("Too large", 413)
        raw = self.rfile.read(n)
        # Requiring JSON stops other websites from posting here with your cookie
        if "application/json" not in self.headers.get("Content-Type", ""):
            raise Bad("Expected JSON", 415)
        try:
            d = json.loads(raw or b"{}")
        except ValueError:
            raise Bad("Bad JSON")
        if not isinstance(d, dict):
            raise Bad("Bad JSON")

        if u.path in ("/api/setup", "/api/login"):
            pw, saved = str(d.get("password") or ""), meta(c, "password")
            if u.path == "/api/setup":
                if len(pw) < 8:
                    raise Bad("Use at least 8 characters")
                if c.execute("INSERT OR IGNORE INTO meta VALUES('password',?)", (hash_pw(pw),)).rowcount == 0:
                    raise Bad("A password is already set", 403)
                return self.login(c)
            now = time.time()
            failures[:] = [t for t in failures if now - t < 300]
            if len(failures) >= 10:
                raise Bad("Too many tries. Wait 5 minutes.", 429)
            if not saved or not hmac.compare_digest(hash_pw(pw, saved.split(":")[0]), saved):
                failures.append(now)
                raise Bad("Wrong password", 403)
            return self.login(c)

        if not self.authed(c):
            raise Bad("Please sign in", 401)
        if u.path == "/api/logout":
            c.execute("DELETE FROM sessions WHERE token=?", (self.token(),))
        elif u.path == "/api/scan":
            threading.Thread(target=scan, daemon=True).start()
        elif u.path == "/api/progress":
            pos, dur = float(d.get("pos") or 0), float(d.get("dur") or 0)
            done = bool(d.get("done")) or (dur > 0 and pos > dur * 0.95)
            if c.execute("SELECT 1 FROM files WHERE id=?", (num_id(d),)).fetchone():
                c.execute("INSERT OR REPLACE INTO progress VALUES(?,?,?,?,?)",
                          (num_id(d), 0 if done else pos, dur, int(done), time.time()))
        elif u.path == "/api/series":
            title = text(d, "title")
            if not title:
                raise Bad("Give the series a name")
            vals = (title, text(d, "platform", 80), text(d, "year", 20), text(d, "actors"), text(d, "notes", 1000),
                    text(d, "director"), text(d, "genres"), text(d, "plot", 1000))
            if d.get("id"):
                c.execute("UPDATE series SET title=?,platform=?,year=?,actors=?,notes=?,director=?,genres=?,plot=? WHERE id=?",
                          (*vals, num_id(d)))
                c.execute("INSERT OR IGNORE INTO aliases VALUES(?,?)", (names.key(title), num_id(d)))
                sid = num_id(d)
            else:
                if c.execute("SELECT 1 FROM aliases WHERE key=?", (names.key(title),)).fetchone():
                    raise Bad("That series is already in the catalogue")
                sid = add_series(c, *vals[:5])
                c.execute("UPDATE series SET director=?,genres=?,plot=? WHERE id=?", (*vals[5:], sid))
            if vals[1]:
                c.execute("INSERT OR IGNORE INTO platforms VALUES(?,'unknown','')", (vals[1],))
            c.commit()
            return self.send(200, {"id": sid})
        elif u.path == "/api/series/delete":
            c.execute("""UPDATE files SET state='review', reason='Its series was removed', series_id=NULL
                         WHERE series_id=? AND state='ok'""", (num_id(d),))
            c.execute("UPDATE files SET suggest_id=NULL WHERE suggest_id=?", (num_id(d),))
            c.execute("DELETE FROM series WHERE id=?", (num_id(d),))
        elif u.path == "/api/tmdb/key":
            k = text(d, "key", 2000)
            if k:
                k = details.clean_key(k)
                details.call(k, "/configuration")
            set_meta(c, "tmdb_key", k)
        elif u.path == "/api/tmdb/all":
            if not tmdb_key(c):
                raise Bad("Add your TMDB key first")
            threading.Thread(target=fill_all, args=(True,), daemon=True).start()
        elif u.path == "/api/tmdb/search":
            if not tmdb_key(c):
                raise Bad("Add your TMDB key in Settings first")
            return self.send(200, details.search(tmdb_key(c), text(d, "q", 200)))
        elif u.path == "/api/tmdb/apply":
            s = c.execute("SELECT * FROM series WHERE id=?", (num_id(d),)).fetchone()
            if not s:
                raise Bad("That series is no longer here", 404)
            apply_details(c, s, details.fetch(tmdb_key(c), num_id({"id": d.get("tmdb_id")})))
        elif u.path == "/api/poster":
            try:
                data = base64.b64decode(str(d.get("image") or ""), validate=True)
            except ValueError:
                raise Bad("That picture couldn't be read")
            save_poster(c, num_id(d), data)
        elif u.path == "/api/poster/frame":
            self.frame_poster(c, num_id(d))
        elif u.path == "/api/platform":
            name = text(d, "name", 80)
            if not name or d.get("status") not in ("blocked", "running", "unknown"):
                raise Bad("Platform needs a name and a status")
            c.execute("INSERT OR REPLACE INTO platforms VALUES(?,?,?)", (name, d["status"], text(d, "detail")))
        elif u.path == "/api/assign":
            self.assign(c, d)
        elif u.path == "/api/file-state":
            if d.get("state") not in ("review", "ignored"):
                raise Bad("Unknown state")
            c.execute("UPDATE files SET state=?, series_id=NULL, reason=? WHERE id=?",
                      (d["state"], "Sent back for review" if d["state"] == "review" else "", num_id(d)))
        else:
            raise Bad("Not found", 404)
        c.commit()
        self.send(200, {"ok": True})

    def frame_poster(self, c, sid):
        eps = episodes(c, sid)
        if not eps:
            raise Bad("This series has no video files yet")
        e = eps[0]
        at = (e["duration"] or 0) * (0.08 + secrets.randbelow(80) / 100)
        try:
            r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-ss", str(at), "-i", os.path.join(MEDIA, e["file"]),
                                "-frames:v", "1", "-vf", "scale=-2:900,crop='min(iw,600)':900", "-f", "image2pipe",
                                "-c:v", "mjpeg", "-q:v", "4", "pipe:1"], capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            raise Bad("Couldn't take a picture from that video")
        if not r.stdout:
            raise Bad("Couldn't take a picture from that video")
        save_poster(c, sid, r.stdout)

    def assign(self, c, d):
        f = c.execute("SELECT * FROM files WHERE id=?", (num_id(d),)).fetchone()
        if not f:
            raise Bad("That file is no longer listed", 404)
        ep = num(d.get("episode"), "Episode")
        if ep is None:
            raise Bad("Enter an episode number")
        title = text(d, "title")
        if not title:
            raise Bad("Choose or type a series name")
        r = c.execute("SELECT id FROM series WHERE title=? COLLATE NOCASE", (title,)).fetchone() or \
            c.execute("SELECT series_id FROM aliases WHERE key=?", (names.key(title),)).fetchone()
        sid = r[0] if r else add_series(c, title, f["platform"] or "")
        c.execute("""UPDATE files SET series_id=?,season=?,part=?,episode=?,state='ok',reason='',suggest_id=NULL
                     WHERE id=?""", (sid, num(d.get("season"), "Season"), num(d.get("part"), "Part"), ep, f["id"]))
        if d.get("remember") and f["tkey"]:
            c.execute("INSERT OR IGNORE INTO aliases VALUES(?,?)", (f["tkey"], sid))
            c.execute("""UPDATE files SET series_id=?,state='ok',reason='',suggest_id=NULL
                         WHERE state='review' AND tkey=? AND episode IS NOT NULL AND platform IS ?""",
                      (sid, f["tkey"], f["platform"]))


def num_id(d):
    try:
        return int(d.get("id"))
    except (TypeError, ValueError):
        raise Bad("Missing id")


if __name__ == "__main__":
    init()
    threading.Thread(target=scan_loop, daemon=True).start()
    print(f"Hawas is running on port {PORT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
