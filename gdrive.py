"""Optional Google Drive persistence (for hosts without a disk, e.g. Render free).

How it works: a service account (a robot Google account) is given Editor access to ONE file in your Drive.
The server keeps that file up to date with a backup of the database, and restores from it on start-up when
the local database is empty. Uses only the standard library + `cryptography` (installed with pdfplumber).

  GDRIVE_FILE_ID              id of the placeholder file in your Drive (the long part of its URL)
  GOOGLE_SERVICE_ACCOUNT_JSON the whole service-account key JSON
"""
import base64
import json
import os
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import db

API = os.environ.get("GDRIVE_API_BASE", "https://www.googleapis.com").rstrip("/")
FILE_ID = os.environ.get("GDRIVE_FILE_ID", "").strip()
SA_RAW = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
DEBOUNCE = float(os.environ.get("GDRIVE_DEBOUNCE", "20"))   # seconds to wait so many uploads = one backup

_lock = threading.RLock()
_timer = None
_tok = {"v": None, "exp": 0}
_state = {"last_ok": "", "last_error": "", "last_action": ""}


def _sa():
    try:
        j = json.loads(SA_RAW, strict=False)
        return j if j.get("client_email") and j.get("private_key") else None
    except ValueError:
        return None


def enabled():
    return bool(FILE_ID and _sa())


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _http(url, method="GET", data=None, headers=None, auth=True, tries=3):
    h = dict(headers or {})
    if auth:
        h["Authorization"] = "Bearer " + _token()
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, data=data, method=method, headers=h)
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf8", "replace")
            try:
                msg = json.loads(body)["error"]
                msg = msg.get("message", msg) if isinstance(msg, dict) else msg
            except Exception:
                msg = body[:200]
            last = RuntimeError(f"Google {e.code}: {msg}")
            if e.code < 500 and e.code != 429:
                raise last
        except urllib.error.URLError as e:
            last = RuntimeError(f"নেটওয়ার্ক সমস্যা: {e.reason}")
        time.sleep(1.5 * (i + 1))
    raise last


def _b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=")


def _token():
    with _lock:
        if _tok["v"] and _tok["exp"] > time.time() + 60:
            return _tok["v"]
        sa, now = _sa(), int(time.time())
        uri = sa.get("token_uri") or "https://oauth2.googleapis.com/token"
        head = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
        claim = _b64(json.dumps({"iss": sa["client_email"], "scope": "https://www.googleapis.com/auth/drive",
                                 "aud": uri, "iat": now, "exp": now + 3600}).encode())
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
        key = serialization.load_pem_private_key(sa["private_key"].encode(), password=None)
        sig = _b64(key.sign(head + b"." + claim, padding.PKCS1v15(), hashes.SHA256()))
        body = urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                       "assertion": (head + b"." + claim + b"." + sig).decode()}).encode()
        j = json.loads(_http(uri, "POST", body, {"Content-Type": "application/x-www-form-urlencoded"}, auth=False))
        _tok.update(v=j["access_token"], exp=now + int(j.get("expires_in", 3600)))
        return _tok["v"]


def _download():
    return _http(f"{API}/drive/v3/files/{FILE_ID}?alt=media&supportsAllDrives=true")


def _upload(data):
    _http(f"{API}/upload/drive/v3/files/{FILE_ID}?uploadType=media&supportsAllDrives=true", "PATCH", data,
          {"Content-Type": "application/octet-stream"})


def _count():
    return db.conn().execute("SELECT count(*) FROM voters").fetchone()[0]


def backup_now():
    if not enabled():
        raise RuntimeError("Google Drive সেট করা নেই")
    with _lock:
        if _count() == 0:   # never overwrite a good Drive backup with an empty database
            _state.update(last_action="skip", last_error="ডেটা খালি, তাই Drive-এর ব্যাকআপ বদলানো হয়নি")
            return {"skipped": True}
        fd, tmp = tempfile.mkstemp(suffix=".db", dir=db.DATA)
        os.close(fd)
        try:
            db.backup_to(tmp)
            data = open(tmp, "rb").read()
        finally:
            os.remove(tmp)
        try:
            _upload(data)
        except Exception as e:
            _state.update(last_action="backup", last_error=str(e))
            raise
        _state.update(last_action="backup", last_ok=_now(), last_error="")
        return {"bytes": len(data)}


def restore_now():
    if not enabled():
        raise RuntimeError("Google Drive সেট করা নেই")
    with _lock:
        try:
            data = _download()
        except Exception as e:
            _state.update(last_action="restore", last_error=str(e))
            raise
        if not data.startswith(b"SQLite format 3"):
            _state.update(last_action="restore", last_error="")
            return {"added": 0, "empty": True}
        fd, tmp = tempfile.mkstemp(suffix=".db", dir=db.DATA)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            added = db.restore_merge(tmp)
        finally:
            os.remove(tmp)
        _state.update(last_action="restore", last_ok=_now(), last_error="")
        return {"added": added}


def restore_if_empty():
    """Called at start-up: bring the data back after a restart that wiped the disk."""
    if not enabled() or _count() > 0:
        return
    try:
        r = restore_now()
        print("Google Drive:", "ফাইল খালি — নতুন শুরু" if r.get("empty") else f"{r['added']} জন ফিরিয়ে আনা হয়েছে")
    except Exception as e:
        print("⚠ Google Drive থেকে ফেরত আনা যায়নি:", e)


def schedule_backup():
    """Call after any change; many quick changes collapse into one upload."""
    global _timer
    if not enabled():
        return

    def run():
        try:
            backup_now()
        except Exception as e:
            _state.update(last_error=str(e))

    with _lock:
        if _timer:
            _timer.cancel()
        _timer = threading.Timer(DEBOUNCE, run)
        _timer.daemon = True
        _timer.start()


def status():
    sa = _sa()
    return {"enabled": enabled(), "account": (sa or {}).get("client_email", ""), "configured_id": bool(FILE_ID),
            "configured_key": bool(sa), **_state}
