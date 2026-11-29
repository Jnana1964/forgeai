"""Deterministic text checks. These are the factory's lie detectors: they never call a model."""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

STOPWORDS = set(
    """a an the and or but if then else of to in on at by for with from as is are was were be been being this that these those
    it its into over under about above below between can could should would will shall may might must do does did done have has had
    not no yes any all each every some such than too very i you he she we they them his her our their your my me us what which who whom
    whose when where why how there here also only just so per via up out more most other same own both few s t
    please tell know want need get give does say says said""".split()
)

_NUM_WORDS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8",
    "nine": "9", "ten": "10", "eleven": "11", "twelve": "12", "fifteen": "15", "twenty": "20", "thirty": "30",
}


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "").lower()
    t = t.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)  # 1,200 -> 1200
    t = re.sub(r"[₹$€£]", " ", t)
    t = re.sub(r"(\d)\s*%", r"\1 percent", t)
    t = re.sub(r"[^\w.\s]|_", " ", t)
    t = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", t)  # keep decimal points only
    return re.sub(r"\s+", " ", t).strip()


try:
    from nltk.stem.porter import PorterStemmer

    _porter = PorterStemmer()
except Exception:  # nltk missing: fall back to a crude suffix stripper
    _porter = None


@lru_cache(maxsize=50000)
def stem(w: str) -> str:
    if len(w) <= 3 or w.isdigit():
        return w
    if _porter is not None:
        return _porter.stem(w)
    for suf in ("ations", "ation", "ments", "ment", "ings", "ing", "ies", "ied", "es", "ed", "ly", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            return w[: -len(suf)] + ("y" if suf in ("ies", "ied") else "")
    return w


def tokens(text: str) -> list[str]:
    out = []
    for w in normalize(text).split():
        w = _NUM_WORDS.get(w, w)
        if w in STOPWORDS:
            continue
        if re.fullmatch(r"\d+\.\d+", w):  # 1475.00 and 1475.0 and 1475 are the same number
            w = w.rstrip("0").rstrip(".")
        out.append(stem(w))
    return out


def numbers(text: str) -> set[str]:
    nums = set()
    for n in re.findall(r"\d+(?:\.\d+)?", normalize(text)):
        n = n.rstrip("0").rstrip(".") if "." in n else n
        nums.add(n.lstrip("0") or "0")
    for w in normalize(text).split():
        if w in _NUM_WORDS:
            nums.add(_NUM_WORDS[w])
    return nums


def coverage(needle: str, haystack: str) -> float:
    """Share of the needle's content tokens that appear in the haystack."""
    nt = set(tokens(needle))
    if not nt:
        return 1.0
    ht = set(tokens(haystack))
    return len(nt & ht) / len(nt)


def fact_present(fact: str, text: str, threshold: float = 0.75) -> bool:
    """A key fact counts as present if every number in it appears and most of its words do."""
    fn = numbers(fact)
    if fn and not fn <= numbers(text):
        return False
    words = [t for t in tokens(fact) if not re.fullmatch(r"[\d.]+", t)]
    if not words:
        return bool(fn)
    return coverage(" ".join(words), text) >= threshold


def quote_in(quote: str, text: str, threshold: float = 0.9) -> bool:
    """Verify that a quote a model claims to have copied really is in the text."""
    q, t = normalize(quote), normalize(text)
    if not q:
        return False
    if q in t:
        return True
    qt = tokens(quote)
    if len(qt) < 3:
        return False
    return coverage(quote, text) >= threshold and numbers(quote) <= numbers(text)


def jaccard(a: str, b: str) -> float:
    sa, sb = set(tokens(a)), set(tokens(b))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def ngrams(text: str, n: int) -> set[tuple]:
    w = normalize(text).split()
    return {tuple(w[i : i + n]) for i in range(len(w) - n + 1)}


def leaks(candidate: str, protected: list[str], n: int = 5, max_cov: float = 0.6) -> str | None:
    """Return the protected text a candidate copies from, if any (used to stop eval leakage into prompts)."""
    cg = ngrams(candidate, n)
    for p in protected:
        if cg & ngrams(p, n):
            return p
        if len(tokens(p)) >= 5 and coverage(p, candidate) >= max_cov:
            return p
    return None


REFUSAL_PATTERNS = [
    r"\bi (?:can ?not|can't|am unable to|am not able to|don't have|do not have)\b",
    r"\bnot (?:covered|mentioned|available|included|specified|stated) in\b",
    r"\boutside (?:my|the|of my) scope\b",
    r"\bno information\b",
    r"\bunable to (?:answer|help|find)\b",
    r"\bthe documents? (?:do|does) not\b",
]


def looks_like_refusal(answer: str) -> bool:
    a = normalize(answer)
    return any(re.search(p, a) for p in REFUSAL_PATTERNS)


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", text.strip())
    return [p.strip() for p in parts if p.strip()]
