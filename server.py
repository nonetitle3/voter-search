#!/usr/bin/env python3
"""Local voter-list server.   python server.py   ->  http://127.0.0.1:8765"""
import json
import os
import sys
import tempfile
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import db
import ingest

PORT = int(os.environ.get("PORT", 8765))
APP = os.path.join(db.BASE, "app.html")
MAX_UPLOAD = 300 * 1024 * 1024
PAGES = {"/upload": ("upload.html", "text/html; charset=utf-8"),
         "/common.css": ("common.css", "text/css; charset=utf-8"),
         "/common.js": ("common.js", "application/javascript; charset=utf-8")}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf8")
        elif isinstance(body, str):
            body = body.encode("utf8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _params(self):
        u = urllib.parse.urlparse(self.path)
        return u.path, {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}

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

    def do_GET(self):
        path, p = self._params()
        try:
            if path in ("/", "/index.html"):
                return self._send(200, open(APP, "rb").read(), "text/html; charset=utf-8")
            if path in PAGES:   # fixed whitelist: upload page + shared css/js
                fn, ctype = PAGES[path]
                return self._send(200, open(os.path.join(db.BASE, fn), "rb").read(), ctype)
            if path == "/api/search":
                return self._send(200, db.search(p))
            if path == "/api/facets":
                return self._send(200, db.facets())
            if path == "/api/sources":
                return self._send(200, db.list_sources())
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
            if path == "/favicon.ico":
                return self._send(204, b"")
            self._send(404, {"error": "not found"})
        except Exception as e:
            self._send(500, {"error": str(e)})

    def do_POST(self):
        path, _ = self._params()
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
                    return self._send(200, {"added": db.restore_merge(tmp)})
                finally:
                    os.remove(tmp)
            if path == "/api/reparse":
                return self._send(200, ingest.reparse_all())
            if path == "/api/rescan":
                return self._send(200, ingest.sync_folder())
            self._send(404, {"error": "not found"})
        except ValueError as e:
            self._send(400, {"error": str(e)})
        except Exception as e:
            self._send(500, {"error": str(e)})

    def do_DELETE(self):
        path, _ = self._params()
        if not self._guard():
            return
        if path.startswith("/api/sources/"):
            return self._send(200, {"removed": db.remove_source(path.rsplit("/", 1)[1])})
        self._send(404, {"error": "not found"})


if __name__ == "__main__":
    db.init()
    n = db.facets()["total"]
    print(f"ডেটাবেস: {db.DB_PATH}  ({n} ভোটার)")
    # localhost only: this data is personal and must not be exposed on the network
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    url = f"http://127.0.0.1:{PORT}"
    print("খুলুন:", url, " (বন্ধ করতে Ctrl+C)")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
