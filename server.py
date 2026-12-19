#!/usr/bin/env python3
"""Voter-list server.   python server.py   ->  http://127.0.0.1:8765

Passwords (optional but REQUIRED before exposing the server to anyone else):
  VOTER_ADMIN_PASSWORD   full access: search + upload PDFs + delete + backup/export
  VOTER_VIEW_PASSWORD    search only
"""
import hmac
import html
import http.cookies
import json
import os
import secrets
import socket
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cloud
import db
import ingest

PORT = int(os.environ.get("PORT", 8765))


def _clean(v):
    return (v or "").strip().strip("'\"").strip()


# Render sets RENDER=true: listen on all interfaces there (a password is mandatory, see check_config)
HOST = _clean(os.environ.get("HOST")) or ("0.0.0.0" if os.environ.get("RENDER") else "127.0.0.1")
APP = os.path.join(db.BASE, "app.html")
MAX_UPLOAD = 300 * 1024 * 1024
PAGES = {"/upload": ("upload.html", "text/html; charset=utf-8"),
         "/common.css": ("common.css", "text/css; charset=utf-8"),
         "/common.js": ("common.js", "application/javascript; charset=utf-8")}
PUBLIC_PATHS = {"/common.css", "/common.js", "/favicon.ico"}          # no secrets in these
ADMIN_ONLY_GET = {"/upload", "/api/sources", "/api/backup", "/api/export.csv", "/api/cloud"}

ADMIN_PW = os.environ.get("VOTER_ADMIN_PASSWORD", "")
VIEW_PW = os.environ.get("VOTER_VIEW_PASSWORD", "")
AUTH = bool(ADMIN_PW or VIEW_PW)
SESSION_TTL = 12 * 3600
SESS = {}      # token -> (role, expiry)
FAILS = {}     # ip -> {"n": failures, "first": ts, "until": blocked-until ts}
SLOCK = threading.Lock()
MAX_FAILS, WINDOW, BLOCK = 5, 600, 600


def login_page(msg=""):
    err = f'<p class="warn">{html.escape(msg)}</p>' if msg else ""
    return f"""<!doctype html><html lang="bn"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>লগইন</title>
<link rel="stylesheet" href="/common.css"></head><body><div class="wrap" style="max-width:420px">
<header><h1>🔒 ভোটার তালিকা</h1><div class="hint" style="margin:0">চালিয়ে যেতে পাসওয়ার্ড দিন</div></header>
<form class="panel" method="post" action="/login">{err}
<label class="grid" style="display:block"><span class="sub">পাসওয়ার্ড</span>
<input type="password" name="password" autofocus autocomplete="current-password" required></label>
<div class="row"><button class="primary" type="submit">প্রবেশ করুন</button></div></form></div></body></html>"""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    # ---------------------------------------------------------------- helpers
    def _send(self, code, body, ctype="application/json; charset=utf-8", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf8")
        elif isinstance(body, str):
            body = body.encode("utf8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, loc, headers=None, code=302):
        self._send(code, b"", "text/plain", {"Location": loc, **(headers or {})})

    def _params(self):
        u = urllib.parse.urlparse(self.path)
        return u.path, {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}

    def _ip(self):
        xff = self.headers.get("X-Forwarded-For")
        return xff.split(",")[0].strip() if xff else self.client_address[0]

    def _token(self):
        c = http.cookies.SimpleCookie()
        try:
            c.load(self.headers.get("Cookie", ""))
        except http.cookies.CookieError:
            return None
        m = c.get("vs")
        return m.value if m else None

    def _role(self):
        """'admin' | 'viewer' | None (not logged in)."""
        if not AUTH:
            return "admin"
        tok = self._token()
        with SLOCK:
            s = SESS.get(tok) if tok else None
            if s and s[1] > time.time():
                return s[0]
            if s:
                SESS.pop(tok, None)
        return None

    def _cookie(self, value, max_age):
        secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
        return {"Set-Cookie": f"vs={value}; Path=/; HttpOnly; SameSite=Lax; Max-Age={max_age}{secure}"}

    def _deny(self, role, api):
        if role is None:
            return self._send(401, {"error": "লগইন করুন"}) if api else self._redirect("/login")
        return self._send(403, {"error": "এই কাজের অনুমতি নেই"}) if api else \
            self._send(403, "<meta charset=utf-8>এই পেজ শুধু অ্যাডমিনের জন্য। <a href='/'>অনুসন্ধানে ফিরুন</a>",
                       "text/html; charset=utf-8")

    def _body_to_file(self, suffix):
        n = int(self.headers.get("Content-Length", 0))
        if n <= 0 or n > MAX_UPLOAD:
            return None
        fd, tmp = tempfile.mkstemp(suffix=suffix, dir=db.DATA)
        with os.fdopen(fd, "wb") as f:
            left = n
            while left:
                chunk = self.rfile.read(min(1 << 20, left))
                if not chunk:
                    break
                f.write(chunk); left -= len(chunk)
        return tmp

    def _guard(self):
        # custom header forces a CORS preflight, so other websites cannot write to this server
        if self.headers.get("X-Requested-With") != "voter":
            self._send(403, {"error": "forbidden"})
            return False
        return True

    # ---------------------------------------------------------------- login
    def _login(self):
        ip, now = self._ip(), time.time()
        with SLOCK:
            f = FAILS.get(ip)
            wait = int(f["until"] - now) if f and f["until"] > now else 0
        if wait:
            return self._send(429, login_page(f"অনেকবার ভুল হয়েছে। {wait // 60 + 1} মিনিট পরে চেষ্টা করুন।"),
                              "text/html; charset=utf-8")
        n = int(self.headers.get("Content-Length", 0))
        if n > 4096:
            return self._send(400, {"error": "too large"})
        form = urllib.parse.parse_qs(self.rfile.read(n).decode("utf8", "replace"))
        pw = form.get("password", [""])[0].encode()
        is_admin = bool(ADMIN_PW) and hmac.compare_digest(pw, ADMIN_PW.encode())
        is_view = bool(VIEW_PW) and hmac.compare_digest(pw, VIEW_PW.encode())
        role = "admin" if is_admin else ("viewer" if is_view else None)
        with SLOCK:
            if role is None:
                f = FAILS.get(ip) or {"n": 0, "first": now, "until": 0}
                if now - f["first"] > WINDOW:
                    f = {"n": 0, "first": now, "until": 0}
                f["n"] += 1
                if f["n"] >= MAX_FAILS:
                    f.update(until=now + BLOCK, n=0, first=now)
                FAILS[ip] = f
            else:
                FAILS.pop(ip, None)
                tok = secrets.token_urlsafe(32)
                SESS[tok] = (role, now + SESSION_TTL)
                for k in [k for k, v in SESS.items() if v[1] < now]:
                    SESS.pop(k, None)
        if role is None:
            return self._send(401, login_page("ভুল পাসওয়ার্ড"), "text/html; charset=utf-8")
        self._redirect("/", self._cookie(tok, SESSION_TTL), 303)

    # ---------------------------------------------------------------- GET
    def do_GET(self):
        path, p = self._params()
        try:
            if path == "/login":
                return self._redirect("/") if not AUTH or self._role() else \
                    self._send(200, login_page(), "text/html; charset=utf-8")
            if path == "/logout":
                with SLOCK:
                    SESS.pop(self._token(), None)
                return self._redirect("/login" if AUTH else "/", self._cookie("", 0))
            if path in PUBLIC_PATHS:
                if path == "/favicon.ico":
                    return self._send(204, b"")
                fn, ctype = PAGES[path]
                return self._send(200, open(os.path.join(db.BASE, fn), "rb").read(), ctype)

            role = self._role()
            api = path.startswith("/api/")
            if role is None:
                return self._deny(None, api)
            if path in ADMIN_ONLY_GET and role != "admin":
                return self._deny(role, api)

            if path in ("/", "/index.html"):
                return self._send(200, open(APP, "rb").read(), "text/html; charset=utf-8")
            if path in PAGES:
                fn, ctype = PAGES[path]
                return self._send(200, open(os.path.join(db.BASE, fn), "rb").read(), ctype)
            if path == "/api/me":
                return self._send(200, {"role": role, "auth": AUTH})
            if path == "/api/search":
                return self._send(200, db.search(p))
            if path == "/api/facets":
                return self._send(200, db.facets())
            if path == "/api/sources":
                return self._send(200, db.list_sources())
            if path == "/api/cloud":
                return self._send(200, cloud.status())
            if path == "/api/export.csv":
                return self._send(200, db.export_csv(p), "text/csv; charset=utf-8",
                                  {"Content-Disposition": 'attachment; filename="voters.csv"'})
            if path == "/api/backup":
                fd, tmp = tempfile.mkstemp(suffix=".db", dir=db.DATA)
                os.close(fd)
                try:
                    db.backup_to(tmp)
                    data = open(tmp, "rb").read()
                finally:
                    os.remove(tmp)
                return self._send(200, data, "application/octet-stream",
                                  {"Content-Disposition": 'attachment; filename="voters-backup.db"'})
            self._send(404, {"error": "not found"})
        except Exception as e:
            self._send(500, {"error": str(e)})

    # ---------------------------------------------------------------- POST / DELETE (admin only)
    def do_POST(self):
        path, _ = self._params()
        if path == "/login" and AUTH:
            return self._login()
        role = self._role()
        if role != "admin":
            return self._deny(role, True)
        if not self._guard():
            return
        try:
            if path == "/api/upload":
                name = os.path.basename(urllib.parse.unquote(self.headers.get("X-Filename", "upload.pdf")))
                if not name.lower().endswith(".pdf"):
                    return self._send(400, {"error": "শুধু PDF ফাইল"})
                tmp = self._body_to_file(".pdf")
                if not tmp:
                    return self._send(400, {"error": "ফাইল খালি বা অতিরিক্ত বড়"})
                try:
                    if open(tmp, "rb").read(5) != b"%PDF-":
                        return self._send(400, {"error": "এটা PDF নয়"})
                    res = ingest.ingest_pdf(tmp, name)
                    if res["status"] == "ok":
                        cloud.schedule_backup()
                    if res["status"] == "ok":  # keep the original for re-processing
                        dest = os.path.join(db.PDFS, name)
                        base, ext = os.path.splitext(name)
                        i = 1
                        while os.path.exists(dest):
                            dest = os.path.join(db.PDFS, f"{base}_{i}{ext}"); i += 1
                        os.replace(tmp, dest)
                        tmp = None
                    return self._send(200, res)
                finally:
                    if tmp and os.path.exists(tmp):
                        os.remove(tmp)
            if path == "/api/restore":
                tmp = self._body_to_file(".db")
                if not tmp:
                    return self._send(400, {"error": "ফাইল খালি বা অতিরিক্ত বড়"})
                try:
                    added = db.restore_merge(tmp)
                    cloud.schedule_backup()
                    return self._send(200, {"added": added})
                finally:
                    os.remove(tmp)
            if path == "/api/reparse":
                r = ingest.reparse_all(); cloud.schedule_backup()
                return self._send(200, r)
            if path == "/api/rescan":
                r = ingest.sync_folder(); cloud.schedule_backup()
                return self._send(200, r)
            if path == "/api/cloud/backup":
                return self._send(200, cloud.backup_now())
            if path == "/api/cloud/restore":
                r = cloud.restore_now(); cloud.schedule_backup()
                return self._send(200, r)
            self._send(404, {"error": "not found"})
        except ValueError as e:
            self._send(400, {"error": str(e)})
        except Exception as e:
            self._send(500, {"error": str(e)})

    def do_DELETE(self):
        path, _ = self._params()
        role = self._role()
        if role != "admin":
            return self._deny(role, True)
        if not self._guard():
            return
        if path.startswith("/api/sources/"):
            r = db.remove_source(path.rsplit("/", 1)[1])
            cloud.schedule_backup()
            return self._send(200, {"removed": r})
        self._send(404, {"error": "not found"})


def check_config():
    if AUTH:
        if not ADMIN_PW:
            sys.exit("VOTER_VIEW_PASSWORD একা দেওয়া যায় না; VOTER_ADMIN_PASSWORD-ও সেট করুন।")
        for name, pw in (("VOTER_ADMIN_PASSWORD", ADMIN_PW), ("VOTER_VIEW_PASSWORD", VIEW_PW)):
            if pw and len(pw) < 8:
                sys.exit(f"{name} কমপক্ষে ৮ অক্ষরের হতে হবে।")
        if VIEW_PW and VIEW_PW == ADMIN_PW:
            sys.exit("অ্যাডমিন ও দেখার পাসওয়ার্ড আলাদা হতে হবে।")
    elif HOST not in ("127.0.0.1", "localhost", "::1"):
        sys.exit("পাসওয়ার্ড ছাড়া এই সার্ভার নেটওয়ার্কে খোলা যাবে না। VOTER_ADMIN_PASSWORD সেট করুন।")


if __name__ == "__main__":
    check_config()
    db.init()
    cloud.restore_if_empty()
    print(f"ডেটাবেস: {db.DB_PATH}  ({db.facets()['total']} ভোটার)")
    print("লগইন:", "চালু (অ্যাডমিন" + (" + দর্শক" if VIEW_PW else "") + ")" if AUTH else
          "বন্ধ — শুধু আপনার নিজের কম্পিউটার থেকে ব্যবহার করুন")
    print("ক্লাউড ব্যাকআপ:", {"github": "চালু (GitHub)", "drive": "চালু (Google Drive)"}.get(cloud.name(), "বন্ধ"))
    try:
        srv = ThreadingHTTPServer((HOST, PORT), H)
    except socket.gaierror as e:      # HOST was typed wrongly (space, URL, ...)
        if not AUTH:
            sys.exit(f"HOST '{HOST}' ঠিক নয় ({e})। খালি রাখুন বা 0.0.0.0 দিন।")
        print(f"⚠ HOST '{HOST}' ঠিক নয় ({e}); 0.0.0.0 ধরে চালাচ্ছি")
        srv = ThreadingHTTPServer(("0.0.0.0", PORT), H)
    url = f"http://127.0.0.1:{PORT}"
    print("খুলুন:", url, " (বন্ধ করতে Ctrl+C)")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
