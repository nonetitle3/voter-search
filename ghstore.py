"""Optional GitHub persistence: a gzip'd database backup kept in a PRIVATE repository (Contents API).
No card / no Google Cloud needed. Standard library only.

  GITHUB_BACKUP_REPO    "owner/repo" of a separate PRIVATE repository (NOT the code repository)
  GITHUB_BACKUP_TOKEN   fine-grained token: only that repo, permission Contents = Read and write
  GITHUB_BACKUP_BRANCH  optional (default: the repo's default branch)
  GITHUB_BACKUP_PATH    optional file name (default voters-backup.db.gz)
"""
import base64
import gzip
import json
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import db

API = os.environ.get("GITHUB_API_BASE", "https://api.github.com").rstrip("/")
TOKEN = os.environ.get("GITHUB_BACKUP_TOKEN", "").strip()
BRANCH = os.environ.get("GITHUB_BACKUP_BRANCH", "").strip()
PATH = (os.environ.get("GITHUB_BACKUP_PATH", "").strip() or "voters-backup.db.gz").lstrip("/")
DEBOUNCE = float(os.environ.get("BACKUP_DEBOUNCE", "20"))   # many quick changes = one commit


def _repo():
    r = os.environ.get("GITHUB_BACKUP_REPO", "").strip()
    r = re.sub(r"^https?://github\.com/", "", r).strip("/")
    r = re.sub(r"\.git$", "", r)
    return r if re.fullmatch(r"[\w.-]+/[\w.-]+", r) else ""


REPO = _repo()
_lock = threading.RLock()
_timer = None
_private_ok = {"until": 0}
_state = {"last_ok": "", "last_error": "", "last_action": ""}


def enabled():
    return bool(REPO and TOKEN)


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _explain(code, msg):
    if code == 401:
        return "GitHub টোকেন ভুল বা মেয়াদ শেষ — নতুন টোকেন বানিয়ে GITHUB_BACKUP_TOKEN বদলান"
    if code == 403:
        return f"টোকেনের অনুমতি নেই (Contents: Read and write লাগবে, শুধু ওই রিপোজিটরির জন্য) — {msg}"
    return f"GitHub {code}: {msg}"


def _req(path, method="GET", payload=None, raw=False, tries=3):
    """Returns (status, body). 404/409/422 are returned for the caller to interpret; other errors raise."""
    h = {"Authorization": "Bearer " + TOKEN, "X-GitHub-Api-Version": "2022-11-28",
         "Accept": "application/vnd.github.raw+json" if raw else "application/vnd.github+json",
         "User-Agent": "voter-search-backup"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        h["Content-Type"] = "application/json"
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(API + path, data=data, method=method, headers=h)
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            body = e.read()
            if e.code in (404, 409, 422):
                return e.code, body
            try:
                msg = json.loads(body).get("message", "")
            except ValueError:
                msg = body[:200].decode("utf8", "replace")
            last = RuntimeError(_explain(e.code, msg))
            if e.code < 500 and e.code != 429:
                raise last
        except urllib.error.URLError as e:
            last = RuntimeError(f"নেটওয়ার্ক সমস্যা: {e.reason}")
        time.sleep(1.5 * (i + 1))
    raise last


def _file_path():
    p = f"/repos/{REPO}/contents/{urllib.parse.quote(PATH)}"
    return p, (f"?ref={urllib.parse.quote(BRANCH)}" if BRANCH else "")


def _check_private():
    """Refuse to touch a public repository: this data is personal."""
    if _private_ok["until"] > time.time():
        return
    code, body = _req(f"/repos/{REPO}")
    if code == 404:
        raise RuntimeError("রিপোজিটরি পাওয়া যায়নি, অথবা টোকেনের সেটার অ্যাক্সেস নেই")
    if json.loads(body).get("private") is not True:
        raise RuntimeError("⚠ ব্যাকআপ রিপোজিটরিটি Public! ভোটারদের তথ্য ফাঁস হতে পারে, তাই সেভ বন্ধ। "
                           "রিপোজিটরিটি Private করুন।")
    _private_ok["until"] = time.time() + 600


def _sha():
    p, q = _file_path()
    code, body = _req(p + q)
    return json.loads(body).get("sha") if code == 200 else None


def _count():
    return db.conn().execute("SELECT count(*) FROM voters").fetchone()[0]


def backup_now():
    if not enabled():
        raise RuntimeError("GitHub ব্যাকআপ সেট করা নেই")
    with _lock:
        if _count() == 0:   # never overwrite a good backup with an empty database
            _state.update(last_action="skip", last_error="ডেটা খালি, তাই ব্যাকআপ বদলানো হয়নি")
            return {"skipped": True}
        fd, tmp = tempfile.mkstemp(suffix=".db", dir=db.DATA)
        os.close(fd)
        try:
            db.backup_to(tmp)
            blob = gzip.compress(open(tmp, "rb").read(), 6)
        finally:
            os.remove(tmp)
        try:
            _check_private()
            p, _ = _file_path()
            sha = _sha()
            for attempt in (1, 2):
                payload = {"message": "backup " + _now(), "content": base64.b64encode(blob).decode()}
                if BRANCH:
                    payload["branch"] = BRANCH
                if sha:
                    payload["sha"] = sha
                code, body = _req(p, "PUT", payload)
                if code in (200, 201):
                    break
                if attempt == 2 or code not in (409, 422):
                    raise RuntimeError(f"GitHub {code}: {json.loads(body).get('message', '')}")
                sha = _sha()      # file changed under us: refresh sha and retry once
        except Exception as e:
            _state.update(last_action="backup", last_error=str(e))
            raise
        _state.update(last_action="backup", last_ok=_now(), last_error="")
        return {"bytes": len(blob)}


def restore_now():
    if not enabled():
        raise RuntimeError("GitHub ব্যাকআপ সেট করা নেই")
    with _lock:
        try:
            _check_private()
            p, q = _file_path()
            code, body = _req(p + q, raw=True)
        except Exception as e:
            _state.update(last_action="restore", last_error=str(e))
            raise
        if code != 200 or body[:2] != b"\x1f\x8b":
            _state.update(last_action="restore", last_error="")
            return {"added": 0, "empty": True}
        data = gzip.decompress(body)
        if not data.startswith(b"SQLite format 3"):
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
    if not enabled() or _count() > 0:
        return
    try:
        r = restore_now()
        print("GitHub ব্যাকআপ:", "ফাইল নেই/খালি — নতুন শুরু" if r.get("empty") else f"{r['added']} জন ফিরিয়ে আনা হয়েছে")
    except Exception as e:
        print("⚠ GitHub থেকে ফেরত আনা যায়নি:", e)


def schedule_backup():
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
    return {"enabled": enabled(), "repo": REPO, "configured_repo": bool(REPO), "configured_token": bool(TOKEN),
            "path": PATH, **_state}
