#!/usr/bin/env python3
"""
Parse Bangladesh Election Commission "চূড়ান্ত ভোটার তালিকা" PDFs (without photo)
into structured records.

Usage:
    pip install pdfplumber
    python build_voter_index.py list1.pdf [list2.pdf ...] -o voters.json [--csv voters.csv]

The PDFs use a legacy "Bangla" TrueType font whose conjunct glyphs (ক্ত, ন্ম, শ্র ...)
and pre-base vowels have no Unicode mapping, so plain text extraction loses or scrambles
them. This script reads raw glyph IDs, maps them to Unicode, and re-orders visual-order
vowel signs / reph into proper logical Unicode order.

Unmapped glyph IDs are reported at the end (shown as ⟦cid:N⟧ in the text) so the
table below can be extended for other PDFs.
"""
import argparse, csv, json, re, sys, collections, unicodedata
import pdfplumber

REPH = ""   # placeholder for the র্ (reph) glyph, repositioned later

# glyph id -> unicode string (derived from the Bangla font used by the Election Commission)
CID = {
    207: "ে", 206: REPH,
    215: "ক্ত", 293: "ন্ম", 279: "দ্দ", 276: "ত্র", 344: "শ্র", 203: "্য",
    314: "ব্দ", 419: "কু", 385: "রু", 384: "সু", 387: "দু", 390: "হু", 388: "শু",
    140: "ণ্", 151: "ণ্", 245: "জ্জ", 327: "ম্ম", 383: "নূ", 316: "ব্ব", 296: "ন্ন",
    332: "ল্ল", 361: "স্ত", 290: "ন্ত", 212: "ক্স", 275: "ত্ত", 369: "স্ত্র", 281: "দ্র",
    259: "ড্র", 292: "ন্দ", 294: "ন্দ", 303: "ন্য", 317: "ব্র", 381: "গু", 308: "প্র",
    324: "ম্ব", 322: "ন্দ্র", 295: "ন্দ্র", 350: "স্ট", 253: "ঞ্জ", 209: "ঞ্জ",
    251: "ঞ্চ", 249: "জ্জ", 250: "জ্জ", 297: "ন্স", 217: "ক্ষ", 366: "স্ব", 336: "ল্প",
    354: "স্ট্র", 216: "জ্জ", 208: "কু", 398: "ম",
}

CONS = set("কখগঘঙচছজঝঞটঠডঢণতথদধনপফবভমযরলশষসহৎ\u09df\u09dc\u09dd")
PRE = set("েিৈ")


def map_chars(chars):
    out, unmapped = [], collections.Counter()
    for c in chars:
        t = c["text"]
        m = re.fullmatch(r"\(cid:(\d+)\)", t)
        if m:
            n = int(m.group(1))
            if n in CID:
                out.append(CID[n])
            else:
                unmapped[n] += 1
                out.append(f"⟦cid:{n}⟧")
        else:
            out.append(t)
    return "".join(out), unmapped


def parse_cluster(s, j):
    """Return end index of a consonant cluster starting at j (C (্ C)* [়])."""
    if j >= len(s) or s[j] not in CONS:
        return None
    k = j + 1
    while k < len(s):
        if s[k] == "়":
            k += 1
        elif s[k] == "্" and k + 1 < len(s) and s[k + 1] in CONS:
            k += 2
        else:
            break
    return k


def reorder(s):
    """Visual order -> logical Unicode order (pre-base vowels, reph)."""
    s = s.replace("◌্", "").replace("◌", "")
    out, i = [], 0
    while i < len(s):
        ch = s[i]
        if ch in PRE:
            k = parse_cluster(s, i + 1)
            if k is None:
                out.append(ch); i += 1; continue
            cl = s[i + 1:k]
            if k < len(s) and s[k] == REPH:
                cl = "র্" + cl; k += 1
            if ch == "ে" and k < len(s) and s[k] == "া":
                out.append(cl + "ো"); k += 1
            elif ch == "ে" and k < len(s) and s[k] == "ৗ":
                out.append(cl + "ৌ"); k += 1
            else:
                out.append(cl + ch)
            i = k
        elif ch in CONS:
            k = parse_cluster(s, i)
            cl = s[i:k]
            if k < len(s) and s[k] == REPH:
                cl = "র্" + cl; k += 1
            out.append(cl); i = k
        elif ch == REPH:
            out.append("র্"); i += 1
        else:
            out.append(ch); i += 1
    # chandrabindu is drawn above the consonant, so the font stores it before the aa-kar: খঁা -> খাঁ
    return re.sub("ঁ([া-ৌ])", r"\1ঁ", "".join(out))


BN = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

REC = re.compile(
    r"(?<![০-৯])([০-৯]{3,4})\.\s*নাম:\s*(?P<name>.*?)\s*ভোটার\s*নং:\s*(?P<voter_no>[০-৯]+)\s*"
    r"পিতা:\s*(?P<father>.*?)\s*মাতা:\s*(?P<mother>.*?)\s*"
    r"পেশা:\s*(?P<occupation>.*?)\s*,\s*জন্ম\s*তারিখ:\s*(?P<dob>[০-৯]{2}/[০-৯]{2}/[০-৯]{4})\s*"
    r"ঠিকানা:\s*(?P<address>.*?)(?=\s*(?<![০-৯])[০-৯]{3,4}\.\s*নাম:|$)",
    re.S,
)


def clean_text(x):
    x = re.sub(r"\s+", " ", x).strip()
    return x


def parse_pdf(path, report):
    records, unmapped_all = [], collections.Counter()
    meta = {}
    with pdfplumber.open(path) as pdf:
        text_pages = []
        for pi, page in enumerate(pdf.pages):
            # drop big watermark glyphs
            chars = [c for c in page.chars if c["size"] < 12.5]
            raw, un = map_chars(chars)
            unmapped_all.update(un)
            text_pages.append(unicodedata.normalize("NFC", reorder(raw)))
        full = "\n".join(text_pages)

    # the first serial number is glued to the header's area number: separate them
    full = re.sub(r"(ভোটার এলাকার নম্বর\s*:\s*[০-৯]{4})(?=[০-৯])", r"\1 ", full)

    # header metadata (first pages)
    for key, pat in {
        "upazila": r"উপজেলা/থানা:\s*(.+?)\s*সিটি",
        "union": r"ক্যাঃ বোঃ\s*:\s*(.+?)\s*ওয়ার্ড নম্বর",
        "ward": r"জন্য\)\s*:\s*([০-৯]+)",
        "area": r"ভোটার এলাকার নাম\s*:\s*(.+?)\s*ভোটার এলাকার নম্বর",
        "area_no": r"ভোটার এলাকার নম্বর\s*:\s*([০-৯]{4})",
        "published": r"প্রকাশের তারিখ:\s*([০-৯/]+)",
    }.items():
        m = re.search(pat, full)
        if m:
            meta[key] = m.group(1)

    head = full[:800]
    for g in ("পুরুষ", "মহিলা", "হিজড়া"):
        if g in head:
            meta["gender"] = g
            break

    for m in REC.finditer(full):
        d = {k: clean_text(v) for k, v in m.groupdict().items()}
        d["serial"] = int(m.group(1).translate(BN))
        addr = d["address"]
        # cut page headers / page numbers that leaked into the last address of a page
        addr = re.split(r"[০-৯]*\s*(?:জেলা:|রেজিস্ট্রেশন অফিসার|চূড়ান্ত|ফরম)", addr)[0]
        d["address"] = clean_text(addr).strip(" ,")
        d["voter_no"] = d["voter_no"].translate(BN)
        d["dob"] = d["dob"].translate(BN)
        d["source"] = path.split("/")[-1]
        d["gender"] = meta.get("gender", "")
        d.update({k: v for k, v in meta.items() if k in ("union", "area", "area_no", "ward", "upazila")})
        for k in ("area_no", "ward"):
            d[k] = d.get(k, "").translate(BN)
        records.append(d)
    report.append((path, len(records), unmapped_all, meta))
    return records


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdfs", nargs="+")
    ap.add_argument("-o", "--out", default="voters.json")
    ap.add_argument("--csv")
    a = ap.parse_args()
    allrec, report = [], []
    for p in a.pdfs:
        allrec += parse_pdf(p, report)
    json.dump(allrec, open(a.out, "w", encoding="utf8"), ensure_ascii=False, separators=(",", ":"))
    if a.csv:
        cols = ["serial", "name", "voter_no", "father", "mother", "occupation", "dob",
                "address", "upazila", "union", "ward", "area", "area_no", "source"]
        with open(a.csv, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader(); w.writerows(allrec)
    for p, n, un, meta in report:
        print(f"{p}: {n} records  meta={meta}")
        if un:
            print("  UNMAPPED glyph ids (add to CID table):", dict(un))
    print("total", len(allrec))


if __name__ == "__main__":
    main()
