"""SQLite storage + search.  Pure standard library (no pdfplumber needed to search)."""
import csv
import datetime
import hashlib
import io
import json
import os
import re
import sqlite3
import threading

from textnorm import fold, norm, skel

BASE = os.path.dirname(os.path.abspath(__file__))
# On a host with a persistent disk (e.g. Render) set VOTER_DATA_DIR=/var/data: database, PDFs and temp files go there.
_DD = os.environ.get("VOTER_DATA_DIR")
DATA = _DD or os.path.join(BASE, "data")
PDFS = os.path.join(DATA, "pdfs") if _DD else os.path.join(BASE, "pdfs")
DB_PATH = os.environ.get("VOTER_DB", os.path.join(DATA, "voters.db"))
SCHEMA_VERSION = 3
PARSER_VERSION = 2   # bump whenever build_voter_index.py output changes
WLOCK = threading.RLock()
_tl = threading.local()

TEXT_FIELDS = ["name", "father", "mother", "occ", "addr"]
SRC_COLS = ["id", "name", "gender", "upazila", "union_name", "ward", "area", "area_no", "published",
            "pub_iso", "parsed", "voters", "new_count", "updated", "skipped", "unmapped", "added_at", "parser_ver"]
VOTER_COLS = (["voter_no", "serial", "name", "father", "mother", "occupation", "dob", "dob_iso",
               "birth_year", "gender", "address", "upazila", "union_name", "ward", "area", "area_no",
               "pub_iso", "source_id"]
              + [f"{f}_n" for f in TEXT_FIELDS] + ["all_n"]
              + [f"{f}_k" for f in TEXT_FIELDS] + ["all_k"]
              + ["village", "para", "district", "village_n", "village_k"])

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources(
  id TEXT PRIMARY KEY, name TEXT NOT NULL, gender TEXT, upazila TEXT, union_name TEXT, ward TEXT,
  area TEXT, area_no TEXT, published TEXT, pub_iso TEXT,
  parsed INTEGER DEFAULT 0, voters INTEGER DEFAULT 0, new_count INTEGER DEFAULT 0,
  updated INTEGER DEFAULT 0, skipped INTEGER DEFAULT 0, unmapped TEXT, added_at TEXT,
  parser_ver INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS voters(
  voter_no TEXT PRIMARY KEY, serial INTEGER, name TEXT, father TEXT, mother TEXT, occupation TEXT,
  dob TEXT, dob_iso TEXT, birth_year INTEGER, gender TEXT, address TEXT, upazila TEXT, union_name TEXT,
  ward TEXT, area TEXT, area_no TEXT, pub_iso TEXT,
  source_id TEXT REFERENCES sources(id) ON DELETE CASCADE,
  name_n TEXT, father_n TEXT, mother_n TEXT, occ_n TEXT, addr_n TEXT, all_n TEXT,
  name_k TEXT, father_k TEXT, mother_k TEXT, occ_k TEXT, addr_k TEXT, all_k TEXT,
  village TEXT, para TEXT, district TEXT, village_n TEXT, village_k TEXT);
CREATE INDEX IF NOT EXISTS ix_v_source ON voters(source_id);
CREATE INDEX IF NOT EXISTS ix_v_occ ON voters(occupation);
CREATE INDEX IF NOT EXISTS ix_v_area ON voters(area);
CREATE INDEX IF NOT EXISTS ix_v_year ON voters(birth_year);
CREATE INDEX IF NOT EXISTS ix_v_name ON voters(name_n);
"""


# ------------------------------------------------------------------ address
_JUNK = re.compile(r"^[.\-#\s]*$|^প্রযোজ্য নয়$")


def split_address(addr):
    """'০৩, বড়মা, মুক্তাগাছা, ময়মনসিংহ' -> (village, para/house, district).
    Voter-list addresses are '[para/house,] village, upazila, district'."""
    parts = [p.strip() for p in (addr or "").split(",")]
    parts = [p for p in parts if p and not _JUNK.match(p)]
    district = parts[-1] if parts else ""
    village = parts[-3] if len(parts) >= 3 else ""
    # a bare 1-2 digit number is just the ward repeated, not a house number
    extra = [p for p in parts[:-3] if not re.fullmatch(r"[০-৯0-9]{1,2}", p)]
    return village, ", ".join(extra), district


def _upgrade(c):
    """Bring a database created by an older version up to date (adds + fills the address columns)."""
    with WLOCK, c:
        have = {r[1] for r in c.execute("PRAGMA table_info(voters)")}
        for col in ("village", "para", "district", "village_n", "village_k"):
            if col not in have:
                c.execute(f"ALTER TABLE voters ADD COLUMN {col} TEXT")
        c.execute("CREATE INDEX IF NOT EXISTS ix_v_ward ON voters(ward)")
        c.execute("CREATE INDEX IF NOT EXISTS ix_v_village ON voters(village_n)")
        c.execute("CREATE INDEX IF NOT EXISTS ix_v_upazila ON voters(upazila)")
        c.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
    backfill_address()


def backfill_address():
    c = conn()
    rows = c.execute("SELECT voter_no, address FROM voters WHERE village IS NULL").fetchall()
    if not rows:
        return 0
    with WLOCK, c:
        for r in rows:
            v, e, dist = split_address(r["address"])
            vn = norm(v)
            c.execute("UPDATE voters SET village=?, para=?, district=?, village_n=?, village_k=? WHERE voter_no=?",
                      (v, e, dist, vn, skel(vn), r["voter_no"]))
    return len(rows)


# ------------------------------------------------------------------ connection / init
def conn():
    c = getattr(_tl, "c", None)
    if c is None or getattr(_tl, "path", None) != DB_PATH:
        c = sqlite3.connect(DB_PATH, timeout=30)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        c.execute("PRAGMA foreign_keys=ON")
        _tl.c, _tl.path = c, DB_PATH
    return c


def _guard_dir(d):
    """Make sure personal data can never be committed to git by accident."""
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, ".gitignore")
    if not os.path.exists(p):
        with open(p, "w") as f:
            f.write("*\n!.gitignore\n")


def init():
    _guard_dir(DATA)
    _guard_dir(PDFS)
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    c = conn()
    with WLOCK, c:
        c.executescript(SCHEMA)
    _upgrade(c)
    migrate_v1()


# ------------------------------------------------------------------ helpers
def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def to_iso(d):
    m = re.fullmatch(r"(\d\d)/(\d\d)/(\d{4})", (d or "").translate(str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")))
    if not m:
        return None
    try:
        return datetime.date(int(m[3]), int(m[2]), int(m[1])).isoformat()
    except ValueError:
        return None


def gender_from_name(name):
    n = (name or "").lower()
    if "female" in n:
        return "মহিলা"
    if "male" in n:
        return "পুরুষ"
    return ""


def make_row(rec, meta, source_id, gender, pub_iso):
    d = {
        "voter_no": rec["voter_no"], "serial": rec.get("serial"), "name": rec.get("name", ""),
        "father": rec.get("father", ""), "mother": rec.get("mother", ""),
        "occupation": rec.get("occupation", ""), "dob": rec.get("dob", ""),
        "address": rec.get("address", ""), "gender": rec.get("gender") or gender or "",
        "upazila": meta.get("upazila") or rec.get("upazila") or "",
        "union_name": meta.get("union") or rec.get("union") or "",
        "ward": meta.get("ward") or rec.get("ward") or "",
        "area": meta.get("area") or rec.get("area") or "",
        "area_no": meta.get("area_no") or rec.get("area_no") or "",
        "pub_iso": pub_iso or "", "source_id": source_id,
    }
    d["dob_iso"] = to_iso(d["dob"])
    d["birth_year"] = int(d["dob_iso"][:4]) if d["dob_iso"] else None
    n = {"name": norm(d["name"]), "father": norm(d["father"]), "mother": norm(d["mother"]),
         "occ": norm(d["occupation"]), "addr": norm(d["address"])}
    for f in TEXT_FIELDS:
        d[f"{f}_n"] = n[f]
        d[f"{f}_k"] = skel(n[f])
    d["village"], d["para"], d["district"] = split_address(d["address"])
    d["village_n"] = norm(d["village"])
    d["village_k"] = skel(d["village_n"])
    d["all_n"] = " ".join([n["name"], n["father"], n["mother"], n["occ"], n["addr"],
                           d["voter_no"], fold(d["dob"]).strip()])
    d["all_k"] = skel(d["all_n"])
    return d


def _insert(c, d, replace=False):
    cols = ",".join(VOTER_COLS)
    q = ",".join("?" for _ in VOTER_COLS)
    c.execute(f"INSERT OR {'REPLACE' if replace else 'ABORT'} INTO voters({cols}) VALUES({q})",
              [d[k] for k in VOTER_COLS])


# ------------------------------------------------------------------ ingest
def add_source(sha, name, meta, recs, unmapped=None, gender="", added_at=None, parser_ver=None):
    """Insert a parsed PDF.  Same voter_no in two lists -> the newer publication date wins."""
    with WLOCK:
        c = conn()
        old = c.execute("SELECT name, parsed FROM sources WHERE id=?", (sha,)).fetchone()
        if old:
            return {"status": "already", "id": sha, "name": old["name"], "count": old["parsed"]}
        gender = gender or meta.get("gender") or gender_from_name(name)
        pub = to_iso(meta.get("published"))
        new = upd = skip = 0
        with c:
            c.execute("INSERT INTO sources(id,name,gender,upazila,union_name,ward,area,area_no,published,"
                      "pub_iso,parsed,unmapped,added_at,parser_ver) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (sha, name, gender, meta.get("upazila", ""), meta.get("union", ""), meta.get("ward", ""),
                       meta.get("area", ""), meta.get("area_no", ""), meta.get("published", ""), pub or "",
                       len(recs), json.dumps(unmapped or {}),
                       added_at or datetime.datetime.now().isoformat(timespec="seconds"),
                       parser_ver or PARSER_VERSION))
            for r in recs:
                d = make_row(r, meta, sha, gender, pub)
                ex = c.execute("SELECT pub_iso FROM voters WHERE voter_no=?", (d["voter_no"],)).fetchone()
                if ex is None:
                    _insert(c, d); new += 1
                elif (pub or "") > (ex["pub_iso"] or ""):
                    _insert(c, d, replace=True); upd += 1
                else:
                    skip += 1
            c.execute("UPDATE sources SET new_count=?, updated=?, skipped=? WHERE id=?", (new, upd, skip, sha))
            c.execute("UPDATE sources SET voters=(SELECT count(*) FROM voters v WHERE v.source_id=sources.id)")
        return {"status": "ok" if recs else "no_records", "id": sha, "name": name, "count": len(recs),
                "new": new, "updated": upd, "skipped": skip, "meta": meta, "unmapped": unmapped or {}}


def remove_source(sid, keep_file=False):
    with WLOCK:
        c = conn()
        row = c.execute("SELECT name FROM sources WHERE id=?", (sid,)).fetchone()
        if not row:
            return False
        with c:
            c.execute("DELETE FROM sources WHERE id=?", (sid,))
        f = os.path.join(PDFS, os.path.basename(row["name"]))
        try:
            if not keep_file and os.path.isfile(f) and sha_file(f) == sid:
                os.remove(f)
        except OSError:
            pass
        return True


def migrate_v1():
    """Import data/records/*.json written by the first version (once)."""
    d = os.path.join(DATA, "records")
    if not os.path.isdir(d):
        return 0
    n = 0
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".json"):
            continue
        p = os.path.join(d, fn)
        try:
            j = json.load(open(p, encoding="utf8"))
            r = add_source(j["id"], j["name"], j.get("meta", {}), j["records"], j.get("unmapped"), parser_ver=1)
            if r["status"] in ("ok", "already"):
                os.replace(p, p + ".migrated")
                n += 1
        except Exception as e:  # keep the old file, never lose data
            print("migration skipped", fn, e)
    return n


# ------------------------------------------------------------------ listing
def list_sources():
    rows = conn().execute("SELECT * FROM sources ORDER BY added_at DESC, name").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["unmapped"] = json.loads(d.get("unmapped") or "{}")
        d["outdated"] = (d.get("parser_ver") or 1) < PARSER_VERSION
        out.append(d)
    return out


def facets():
    c = conn()
    q = lambda sql: [dict(r) for r in c.execute(sql).fetchall()]
    return {
        "total": c.execute("SELECT count(*) FROM voters").fetchone()[0],
        "occupations": q("SELECT occupation AS v, count(*) AS n FROM voters WHERE occupation<>'' "
                         "GROUP BY occupation ORDER BY n DESC, v"),
        "areas": q("SELECT area AS v, count(*) AS n FROM voters WHERE area<>'' GROUP BY area ORDER BY v"),
        "wards": q("SELECT ward AS v, count(*) AS n FROM voters WHERE ward<>'' GROUP BY ward "
                   "ORDER BY length(ward), ward"),
        "upazilas": q("SELECT upazila AS v, count(*) AS n FROM voters WHERE upazila<>'' GROUP BY upazila ORDER BY v"),
        "villages": q("SELECT village AS v, count(*) AS n FROM voters WHERE village<>'' "
                      "GROUP BY village ORDER BY n DESC, v LIMIT 1000"),
        "unions": q("SELECT union_name AS v, count(*) AS n FROM voters WHERE union_name<>'' "
                    "GROUP BY union_name ORDER BY v"),
        "genders": q("SELECT gender AS v, count(*) AS n FROM voters WHERE gender<>'' GROUP BY gender"),
        "sources": q("SELECT id AS v, name AS label, voters AS n FROM sources ORDER BY name"),
    }


# ------------------------------------------------------------------ search
ALIAS = {"name": "name", "নাম": "name", "father": "father", "পিতা": "father", "বাবা": "father",
         "mother": "mother", "মাতা": "mother", "মা": "mother",
         "occ": "occ", "occupation": "occ", "পেশা": "occ",
         "addr": "addr", "address": "addr", "ঠিকানা": "addr",
         "village": "village", "গ্রাম": "village", "no": "no", "voter": "no", "voter_no": "no", "ভোটার": "no", "নং": "no"}
SORTS = {"serial": "v.serial", "name": "v.name_n", "voter_no": "v.voter_no", "father": "v.father_n",
         "mother": "v.mother_n", "occupation": "v.occ_n", "dob": "v.dob_iso", "address": "v.addr_n",
         "area": "v.area", "village": "v.village_n"}


def parse_query(q, default="all"):
    """'রহিম পিতা:আলী' -> [('all','রহিম'), ('father','আলী')]"""
    default = ALIAS.get(default, default) if default != "all" else "all"
    terms = []
    for raw in (q or "").split():
        f = default
        m = re.match(r"^([^:：]+)[:：](.+)$", raw)
        if m and m.group(1).lower() in ALIAS:
            f, raw = ALIAS[m.group(1).lower()], m.group(2)
        for w in norm(raw).split():
            terms.append((f, w))
    return terms


def _years_ago(n):
    t = datetime.date.today()
    try:
        return t.replace(year=t.year - n)
    except ValueError:
        return t.replace(year=t.year - n, day=28)


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _build(p, loose):
    terms = parse_query(p.get("q", ""), p.get("field", "all") or "all")
    # separate boxes (name / father / mother / voter no / address / occupation) are all ANDed together
    for key, fld in (("name", "name"), ("father", "father"), ("mother", "mother"),
                     ("no", "no"), ("addr", "addr"), ("occq", "occ"), ("village", "village")):
        if p.get(key):
            terms += parse_query(p[key], fld)
    where, wp, score, sp = ["1=1"], [], [], []
    for f, t in terms:
        if f == "no":
            digits = re.sub(r"\D", "", t)
            if digits:
                where.append("instr(v.voter_no,?)>0"); wp.append(digits)
            continue
        tk = skel(t) if loose else t
        if not tk:
            continue
        col = f"v.{f}_{'k' if loose else 'n'}"
        where.append(f"instr({col},?)>0"); wp.append(tk)
        score.append(f"(CASE WHEN instr(' '||{col},?)>0 THEN 2 ELSE 1 END)"); sp.append(" " + tk)
    names = [t for f, t in terms if f in ("name", "all")]
    if names and not loose:
        score.append("(CASE WHEN v.name_n=? THEN 5 ELSE 0 END)"); sp.append(" ".join(names))
    for key, col in (("occ", "v.occupation"), ("area", "v.area"), ("union", "v.union_name"),
                     ("source", "v.source_id"), ("gender", "v.gender"), ("ward", "v.ward"),
                     ("upazila", "v.upazila"), ("district", "v.district")):
        if p.get(key):
            where.append(f"{col}=?"); wp.append(p[key])
    a, b = _int(p.get("age_min")), _int(p.get("age_max"))
    if a is not None:
        where.append("v.dob_iso<=?"); wp.append(_years_ago(a).isoformat())
    if b is not None:
        where.append("v.dob_iso>?"); wp.append(_years_ago(b + 1).isoformat())
    for key, op in (("year_min", ">="), ("year_max", "<=")):
        y = _int(p.get(key))
        if y is not None:
            where.append(f"v.birth_year{op}?"); wp.append(y)
    return terms, " AND ".join(where), wp, score, sp


def _order(p, score, sp):
    sort = p.get("sort") or ""
    if sort in SORTS:
        d = "DESC" if p.get("dir") == "desc" else "ASC"
        return f" ORDER BY {SORTS[sort]} {d}, v.source_id, v.serial", []
    if score:
        return f" ORDER BY ({'+'.join(score)}) DESC, v.source_id, v.serial", sp
    return " ORDER BY v.source_id, v.serial", []


def _age(iso):
    if not iso:
        return None
    y, m, d = map(int, iso.split("-"))
    t = datetime.date.today()
    return t.year - y - ((t.month, t.day) < (m, d))


def _row(r):
    d = dict(r)
    return {"voter_no": d["voter_no"], "serial": d["serial"], "name": d["name"], "father": d["father"],
            "mother": d["mother"], "occupation": d["occupation"], "dob": d["dob"], "age": _age(d["dob_iso"]),
            "address": d["address"], "gender": d["gender"], "upazila": d["upazila"], "union": d["union_name"],
            "ward": d["ward"], "area": d["area"], "source": d["source"],
            "village": d["village"], "para": d["para"], "district": d["district"]}


SELECT = ("SELECT v.voter_no,v.serial,v.name,v.father,v.mother,v.occupation,v.dob,v.dob_iso,v.address,"
          "v.gender,v.upazila,v.union_name,v.ward,v.area,v.village,v.para,v.district,s.name AS source "
          "FROM voters v LEFT JOIN sources s ON s.id=v.source_id")


def search(p):
    c = conn()
    loose = False
    for attempt in (False, True):
        terms, where, wp, score, sp = _build(p, attempt)
        total = c.execute(f"SELECT count(*) FROM voters v WHERE {where}", wp).fetchone()[0]
        if total or attempt or not terms or all(f == "no" for f, _ in terms):
            loose = attempt and total > 0
            break
    size = min(max(_int(p.get("size")) or 50, 1), 500)
    pages = max(1, -(-total // size))
    page = min(max(_int(p.get("page")) or 1, 1), pages)
    order, op = _order(p, score, sp)
    rows = c.execute(f"{SELECT} WHERE {where}{order} LIMIT ? OFFSET ?",
                     wp + op + [size, (page - 1) * size]).fetchall()
    return {"total": total, "page": page, "pages": pages, "size": size, "loose": loose,
            "terms": [] if loose else terms, "rows": [_row(r) for r in rows]}


EXPORT_COLS = ["serial", "name", "voter_no", "father", "mother", "occupation", "dob", "age", "village", "ward",
               "para", "address", "union", "area", "upazila", "district", "gender", "source"]


def export_csv(p):
    c = conn()
    r = search({**p, "page": 1, "size": 1})
    loose = r["loose"]
    _, where, wp, score, sp = _build(p, loose)
    order, op = _order(p, score, sp)
    buf = io.StringIO()
    buf.write("﻿")
    w = csv.writer(buf)
    w.writerow(EXPORT_COLS)
    for row in c.execute(f"{SELECT} WHERE {where}{order}", wp + op):
        d = _row(row)
        w.writerow([d[k] for k in EXPORT_COLS])
    return buf.getvalue()


# ------------------------------------------------------------------ backup / restore
def backup_to(path):
    dst = sqlite3.connect(path)
    try:
        conn().backup(dst)
    finally:
        dst.close()


def restore_merge(path):
    """Merge another voters.db (a backup) into this one without overwriting anything newer."""
    chk = sqlite3.connect(path)
    try:
        names = {r[0] for r in chk.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"voters", "sources"} <= names:
            raise ValueError("এটা ভোটার ডেটাবেস ব্যাকআপ নয়")
        scol = {r[1] for r in chk.execute("PRAGMA table_info(sources)")}
        vcol = {r[1] for r in chk.execute("PRAGMA table_info(voters)")}
    finally:
        chk.close()
    sc = [c for c in SRC_COLS if c in scol and c not in ("voters", "new_count", "updated", "skipped")]
    vc = [c for c in VOTER_COLS if c in vcol]
    if not {"voter_no", "source_id", "name_n"} <= set(vc):
        raise ValueError("ব্যাকআপটি পুরোনো সংস্করণের; নতুন সংস্করণে আবার PDF দিন")
    with WLOCK:
        c = conn()
        c.execute("ATTACH DATABASE ? AS bk", (path,))
        try:
            with c:
                c.execute(f"INSERT OR IGNORE INTO sources({','.join(sc)}) SELECT {','.join(sc)} FROM bk.sources")
                before = c.execute("SELECT count(*) FROM voters").fetchone()[0]
                c.execute(f"INSERT OR IGNORE INTO voters({','.join(vc)}) SELECT {','.join(vc)} FROM bk.voters "
                          "WHERE source_id IN (SELECT id FROM main.sources)")
                after = c.execute("SELECT count(*) FROM voters").fetchone()[0]
                c.execute("UPDATE sources SET voters=(SELECT count(*) FROM voters v WHERE v.source_id=sources.id)")
        finally:
            c.execute("DETACH DATABASE bk")
    backfill_address()      # backups from older versions have no village/para columns
    return after - before
