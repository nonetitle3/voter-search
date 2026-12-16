"""Bangla text normalisation used for fuzzy search (must match the JS highlighter loosely)."""
import re
import unicodedata

_DIG = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
# spelling variants that people mix up: ি/ী, ু/ূ, ন/ণ, শ/ষ/স/ছ, য/জ ...
_FOLD = {"ী": "ি", "ূ": "ু", "ণ": "ন", "শ": "স", "ষ": "স", "ছ": "স", "য": "জ",
         "ৎ": "ত", "ং": "ঙ", "ৈ": "ই", "ৌ": "উ"}
_DROP = set("্ঃঁ‌‍়")          # hasanta, visarga, chandrabindu, ZWNJ/ZWJ, nukta
_PUNCT = set(".,:;()-/'\"|")
_SKEL = re.compile("[ািুেো]")


def fold(s):
    out = []
    for c in unicodedata.normalize("NFC", s or ""):
        if c in _DROP:
            continue
        if c in _PUNCT:
            c = " "
        c = c.translate(_DIG)
        out.append(_FOLD.get(c, c).lower())
    return "".join(out)


_HONOR_RAW = ["মোঃ", "মো:", "মোহাম্মদ", "মোহাম্মাদ", "মুহাম্মদ", "মোহামদ", "মোসাঃ", "মোসাম্মত",
              "মোসাম্মৎ", "মোছাঃ", "মোছাম্মত", "মোছাম্মৎ", "মোসা:", "মোছা:"]
HONOR = {fold(w).strip() for w in _HONOR_RAW}


def norm(s):
    """Folded, honorific-free, single-spaced."""
    return " ".join(w for w in fold(s).split() if w not in HONOR)


def skel(s):
    """Vowel-sign-free skeleton: last-resort fuzzy match (মোস্তাফা ~ মোস্তফা)."""
    return _SKEL.sub("", s or "")
