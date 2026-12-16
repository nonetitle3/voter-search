"""PDF -> database.  pdfplumber is imported lazily so searching works even if it is missing."""
import os

import db


def ingest_pdf(path, display_name=None):
    try:
        import build_voter_index as P
    except ImportError as e:
        raise RuntimeError("pdfplumber ইনস্টল নেই। Terminal-এ চালান: "
                           "pip install --default-timeout=120 --retries 10 pdfplumber") from e
    sha = db.sha_file(path)
    name = display_name or os.path.basename(path)
    old = db.conn().execute("SELECT name, parsed FROM sources WHERE id=?", (sha,)).fetchone()
    if old:  # same file already in the database: skip the slow parse
        return {"status": "already", "id": sha, "name": old["name"], "count": old["parsed"]}
    report = []
    recs = P.parse_pdf(path, report)
    _, _, unmapped, meta = report[0]
    return db.add_source(sha, name, meta, recs, {str(k): v for k, v in unmapped.items()},
                         gender=meta.get("gender", ""), parser_ver=db.PARSER_VERSION)


def sync_folder():
    out = []
    for fn in sorted(os.listdir(db.PDFS)):
        if fn.lower().endswith(".pdf"):
            try:
                out.append(ingest_pdf(os.path.join(db.PDFS, fn), fn))
            except Exception as e:
                out.append({"status": "error", "name": fn, "error": str(e)})
    return out


def reparse_all(only_outdated=True):
    """Re-read stored PDFs with the current parser (after a parser fix). Needs the PDFs in pdfs/."""
    done, missing = [], []
    have = {}
    for fn in os.listdir(db.PDFS):
        if fn.lower().endswith(".pdf"):
            p = os.path.join(db.PDFS, fn)
            have[db.sha_file(p)] = (p, fn)
    for s in db.list_sources():
        if only_outdated and not s["outdated"]:
            continue
        if s["id"] not in have:
            missing.append(s["name"])
            continue
        p, fn = have[s["id"]]
        db.remove_source(s["id"], keep_file=True)
        r = ingest_pdf(p, s["name"])
        done.append({"name": s["name"], "status": r["status"], "count": r.get("count")})
    return {"reparsed": done, "missing_pdf": missing}
