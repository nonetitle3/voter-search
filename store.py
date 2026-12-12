"""Storage layer: ingest PDFs incrementally, merge, dedupe, export."""
import hashlib, json, os, threading
import build_voter_index as P

BASE = os.path.dirname(os.path.abspath(__file__))
PDFS = os.path.join(BASE, "pdfs")
DATA = os.path.join(BASE, "data")
REC = os.path.join(DATA, "records")
LOCK = threading.RLock()
for d in (PDFS, REC):
    os.makedirs(d, exist_ok=True)


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def _rec_path(h):
    return os.path.join(REC, h + ".json")


def ingest(path, display_name=None):
    """Parse one PDF (skipped if the same file was already ingested)."""
    with LOCK:
        h = sha(path)
        name = display_name or os.path.basename(path)
        if os.path.exists(_rec_path(h)):
            old = json.load(open(_rec_path(h), encoding="utf8"))
            return {"status": "already", "name": old["name"], "id": h, "count": old["count"]}
        report = []
        recs = P.parse_pdf(path, report)
        _, n, unmapped, meta = report[0]
        for r in recs:
            r["source"] = name
        out = {"id": h, "name": name, "count": len(recs), "meta": meta,
               "unmapped": {str(k): v for k, v in unmapped.items()}, "records": recs}
        if recs:
            json.dump(out, open(_rec_path(h), "w", encoding="utf8"), ensure_ascii=False)
        return {"status": "ok" if recs else "no_records", "name": name, "id": h,
                "count": len(recs), "meta": meta, "unmapped": out["unmapped"]}


def sync_folder():
    """Ingest every PDF in pdfs/ that is new."""
    res = []
    for fn in sorted(os.listdir(PDFS)):
        if fn.lower().endswith(".pdf"):
            res.append(ingest(os.path.join(PDFS, fn), fn))
    return res


def sources():
    out = []
    for fn in sorted(os.listdir(REC)):
        d = json.load(open(os.path.join(REC, fn), encoding="utf8"))
        m = d.get("meta", {})
        out.append({"id": d["id"], "name": d["name"], "count": d["count"], "upazila": m.get("upazila"),
                    "union": m.get("union"), "area": m.get("area"), "published": m.get("published"),
                    "unmapped": d.get("unmapped", {})})
    return out


def remove(h):
    with LOCK:
        p = _rec_path(h)
        if os.path.exists(p):
            d = json.load(open(p, encoding="utf8"))
            os.remove(p)
            f = os.path.join(PDFS, d["name"])
            if os.path.exists(f) and sha(f) == h:
                os.remove(f)
            return True
        return False


def all_records():
    seen, out = set(), []
    for fn in sorted(os.listdir(REC)):
        d = json.load(open(os.path.join(REC, fn), encoding="utf8"))
        for r in d["records"]:
            if r["voter_no"] in seen:
                continue
            seen.add(r["voter_no"])
            out.append(r)
    return out


def export_static():
    """data/voters.js lets app.html work by double-click (no server)."""
    recs = all_records()
    js = "window.VOTERS=" + json.dumps(recs, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/") + ";"
    with open(os.path.join(DATA, "voters.js"), "w", encoding="utf8") as f:
        f.write(js)
    return len(recs)
