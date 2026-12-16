#!/usr/bin/env python3
"""Bulk import: put PDFs in pdfs/ then run  python import_pdfs.py  (already-imported files are skipped)."""
import db
import ingest

import sys
db.init()
if "--reparse" in sys.argv:   # after a parser update: rebuild old records from the stored PDFs
    print(ingest.reparse_all(only_outdated="--all" not in sys.argv))
for r in ingest.sync_folder():
    extra = f" (নতুন {r['new']}, হালনাগাদ {r['updated']}, বাদ {r['skipped']})" if r["status"] == "ok" else ""
    print(f"{r['status']:10} {r['name']}  {r.get('count', '')}{extra}  {r.get('error', '')}")
print("মোট ভোটার:", db.facets()["total"])
