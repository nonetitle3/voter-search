#!/usr/bin/env python3
"""Local voter-list system.  python server.py  ->  http://127.0.0.1:8765
Upload PDFs in the page (or drop them into pdfs/ and restart / press 'Rescan')."""
import json, os, sys, threading, urllib.parse, webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import store

PORT = int(os.environ.get("PORT", 8765))
APP = os.path.join(store.BASE, "app.html")


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf8")
        elif isinstance(body, str):
            body = body.encode("utf8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        p = urllib.parse.urlparse(self.path).path
        if p in ("/", "/index.html"):
            return self._send(200, open(APP, "rb").read(), "text/html; charset=utf-8")
        if p == "/api/voters":
            return self._send(200, store.all_records())
        if p == "/api/sources":
            return self._send(200, store.sources())
        if p == "/data/voters.js":
            return self._send(200, "window.VOTERS=null;", "application/javascript")
        self._send(404, {"error": "not found"})

    def do_POST(self):
        p = urllib.parse.urlparse(self.path).path
        if p == "/api/upload":
            name = os.path.basename(urllib.parse.unquote(self.headers.get("X-Filename", "upload.pdf")))
            if not name.lower().endswith(".pdf"):
                return self._send(400, {"error": "PDF only"})
            n = int(self.headers.get("Content-Length", 0))
            data = self.rfile.read(n)
            if not data.startswith(b"%PDF"):
                return self._send(400, {"error": "not a PDF"})
            dest = os.path.join(store.PDFS, name)
            base, ext = os.path.splitext(name)
            i = 1
            while os.path.exists(dest):
                dest = os.path.join(store.PDFS, f"{base}_{i}{ext}"); i += 1
            with open(dest, "wb") as f:
                f.write(data)
            try:
                res = store.ingest(dest, os.path.basename(dest))
            except Exception as e:  # unreadable / unexpected layout
                os.remove(dest)
                return self._send(500, {"error": str(e)})
            if res["status"] != "ok":
                os.remove(dest)  # duplicate or empty: don't keep the copy
            return self._send(200, res)
        if p == "/api/rescan":
            return self._send(200, store.sync_folder())
        self._send(404, {"error": "not found"})

    def do_DELETE(self):
        p = urllib.parse.urlparse(self.path).path
        if p.startswith("/api/sources/"):
            return self._send(200, {"removed": store.remove(p.rsplit("/", 1)[1])})
        self._send(404, {"error": "not found"})


if __name__ == "__main__":
    res = store.sync_folder()
    print(f"pdfs/ folder: {sum(1 for r in res if r['status']=='ok')} new, {len(res)} total")
    # bind to localhost only: this data is personal and must not be exposed on the network
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    url = f"http://127.0.0.1:{PORT}"
    print("Open", url, " (Ctrl+C to stop)")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
