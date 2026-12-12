#!/usr/bin/env python3
"""No-server mode: python build_all.py  -> parses new PDFs in pdfs/ and writes data/voters.js,
then just double-click app.html."""
import store
for r in store.sync_folder():
    print(f"{r['status']:10} {r['name']}  {r.get('count','')}  {('UNMAPPED '+str(r['unmapped'])) if r.get('unmapped') else ''}")
print("total voters:", store.export_static())
