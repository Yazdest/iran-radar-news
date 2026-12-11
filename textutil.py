"""Text helpers shared by main (dedup) and translator (grounding checks)."""
from __future__ import annotations

import re

import config

STOP = {
    "the", "and", "for", "with", "after", "over", "says", "said", "that", "this", "from", "amid",
    "است", "شد", "شود", "کرد", "کرده", "اعلام", "گفت", "گفته", "درباره", "برای", "از", "به", "در", "با",
    "این", "آن", "که", "را", "هم", "یک", "خبر", "فوری", "منتشر", "گزارش", "شده", "بود", "اند",
}

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_MARKS = re.compile(r"[ً-ٰٟـ‎‏]")


def norm(text: str) -> str:
    """Normalise Persian/Arabic variants so the same event written two ways compares equal."""
    t = (text or "").replace("ي", "ی").replace("ك", "ک").replace("ة", "ه").replace("ۀ", "ه")
    t = t.replace("‌", " ")          # half-space (ZWNJ) -> space
    t = _MARKS.sub("", t)
    return t.translate(_DIGITS).lower()   # Persian/Arabic digits -> ASCII


def tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+|[ء-ۓ]+", norm(text)) if len(w) > 2 and w not in STOP}


_FA_SUFFIX_RE = re.compile(r"(?:هایی|های|ها|ات|ان|ین|ای|ی|ه)$")
_EN_SUFFIX_RE = re.compile(r"(?:ing|ed|es|s)$")


def stem(word: str) -> str:
    """Light, language-aware suffix strip so «حمله / حملات / حمله‌ای» and «strike / strikes» compare equal."""
    if len(word) <= 4:
        return word
    return _EN_SUFFIX_RE.sub("", word) if word[0] < "\u0600" else _FA_SUFFIX_RE.sub("", word)


def stems(text: str) -> set[str]:
    return {stem(w) for w in tokens(text)}


def numbers_core(text: str) -> set[str]:
    """Figures that identify a report (casualties, prices...). Year-like numbers (1300–2100) are ignored: «۲۰۲۶»
    or «۱۴۰۵» in one text must not make it a different story from a text that does not repeat the year."""
    return {n for n in numbers_loose(text) if not (len(n) == 4 and 1300 <= int(n) <= 2100)}


def concepts(text: str) -> tuple[frozenset, frozenset, frozenset]:
    """(entities, topics, polarity) of a text, language independent (see config.CONCEPT_PATTERNS)."""
    # «US» in capitals is the country; the lower-case pronoun «us» must not match (norm() lower-cases everything).
    value = norm(re.sub(r"\bU\.?S\.?(?=\W|$)", "USA", text or ""))
    found: dict[str, set] = {"entity": set(), "topic": set(), "polarity": set()}
    for name, kind, rx in config.CONCEPT_PATTERNS:
        if rx.search(value):
            found[kind].add(name)
    return frozenset(found["entity"]), frozenset(found["topic"]), frozenset(found["polarity"])


def numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+", norm(text)))


def numbers_loose(text: str) -> set[str]:
    """Like numbers() but «1,500» / «۱٬۵۰۰» count as 1500 (used to compare a rewrite with its source)."""
    value = re.sub(r"(?<=\d)[,٬،](?=\d{3}\b)", "", norm(text))
    return set(re.findall(r"\d+", value))


def places(text: str) -> set[str]:
    value = norm(text)
    return {name for name, rx in config.PLACE_PATTERNS if rx.search(value)}


def actions(text: str) -> set[str]:
    value = norm(text)
    return {name for name, rx in config.ACTION_PATTERNS if rx.search(value)}


# ---- advertising lines (wfwitness and others append casino / betting / crypto promos) -------------------------
_AD_LINE_RE = re.compile(
    r"\bcasino\b|\bsportsbook\b|\brainbet\b|\bcrypto\s+(?:casino|betting|gambling)\b|"
    r"\b(?:non|no)[-\s]?kyc\b|غیر\s*kyc|\bfree\s+spins?\b|\bpromo\s*code\b|\bbetting\s+(?:site|platform|bonus)\b|"
    r"\bwelcome\s+bonus\b|\bdeposit\s+bonus\b|\bbonus\s+up\s+to\b|\b\d+\s*%\s*bonus\b|\bplay\s+now\b|\bwin\s+big\b|"
    r"\b(?:use|enter)\s+(?:promo\s+)?code\b|\bsign\s*up\s+(?:now|today|and\s+get)\b|\bprediction\s+market\s+bonus\b|[+＋]\s*(?:18|۱۸)(?!\d)|(?<!\d)(?:18|۱۸)\s*[+＋]|"
    r"کازینو|شرط[\s\u200c]*بندی|سایت\s+شرط|کد\s*تخفیف|کد\s*پروموشن", re.I)
# A bare domain («Rainbet.com», «site.io/ref») on a short line is a promo, except well-known news/social hosts.
_BARE_DOMAIN_RE = re.compile(
    r"(?<![\w@.])(?!(?:x|twitter|youtube|youtu|t|truthsocial|instagram|facebook|telegram|wikipedia)\.)"
    r"[a-z0-9][a-z0-9-]{1,30}\.(?:com|io|net|org|bet|gg|me|co|xyz|app|ai|ly|tv|win|club|vip|casino|fun|top)\b", re.I)


def is_ad_line(line: str) -> bool:
    line = (line or "").strip()
    if not line:
        return False
    if _AD_LINE_RE.search(line):
        return True
    return len(line) <= 160 and bool(_BARE_DOMAIN_RE.search(line))


# ---- teasers: «جزئیات در 👇👇», «ادامه خبر را اینجا بخوانید» point at text that is NOT part of our post -------------
_ARROWS_RE = re.compile("(?:[\U0001F447\U0001F446⬇⤵][\U0001F3FB-\U0001F3FF️]*\\s*)+")
_W = r"[\s‌]+"
_HEAD = r"(?:جز[ئیي][یي]ات|ادامه|متن|شرح|مشروح)"
_QUAL = rf"(?:{_W}(?:کامل|بیشتر|تکمیلی|این|آن|خبر|مطلب|گزارش|ماجرا))*"
_WHERE = rf"(?:ادامه|(?:متن{_W})?(?:زیر|پایین|ذیل)|لینک(?:{_W}(?:زیر|پایین))?|اینجا|کامنت(?:[\s‌]*ها)?|پست{_W}بعدی?)"
_READ = rf"(?:بخوانید|ببینید|مشاهده{_W}(?:کنید|نمایید)|دنبال{_W}کنید)"
_TEASER = (
    # «جزئیات در ادامه», «ادامه خبر در لینک زیر», «متن کامل را اینجا بخوانید»
    rf"{_HEAD}{_QUAL}(?:{_W}را)?(?:{_W}در)?{_W}{_WHERE}(?:{_W}(?:خبر|مطلب))?(?:{_W}(?:{_READ}|آمده{_W}است))?|"
    # «جزئیات بیشتر را بخوانید», «جزئیات توافق را اینجا ببینید»
    rf"{_HEAD}(?:{_W}[^\s.!؟?؛]+){{0,3}}?(?:{_W}را)?(?:{_W}(?:در{_W})?{_WHERE})?{_W}{_READ}|"
    # dangling «جزئیات در» / «ادامه خبر»
    rf"(?:جز[ئیي][یي]ات|ادامه){_QUAL}{_W}در|ادامه{_W}(?:خبر|مطلب)|جز[ئیي][یي]ات{_W}بیشتر|"
    rf"در{_W}ادامه{_W}{_READ}"
)
_TEASER_END_RE = re.compile(rf"(?:^|(?<=[\s‌(\[«|/،:–—-]))(?:{_TEASER})[\s)\]».:!…]*$")
_RELATED_RE = re.compile(rf"^[\s(\[]*(?:بیشتر{_W}بخوانید|بخوانید{_W}:|بیشتر{_W}ببینید)")


def strip_teasers(line: str) -> str:
    """Remove «see below» pointers from one line, keeping every sentence that carries facts."""
    kept = []
    for sentence in re.split(r"(?<=[.!؟?؛])\s+", _ARROWS_RE.sub(" ", line or "").strip()):
        if _RELATED_RE.match(sentence):
            continue
        cleaned = _TEASER_END_RE.sub("", sentence)
        if cleaned != sentence:
            cleaned = cleaned.rstrip(" ‌،,:;؛|/([«–—-")
        if cleaned.strip():
            kept.append(cleaned.strip())
    return re.sub(r"[ \t]{2,}", " ", " ".join(kept))


# A sentence ends at . ! ؟ ? ؛ ONLY when whitespace (or the end) follows: the dot of «۳.۵ میلیارد» or «v2.1» is not
# an end, and neither is the dot of a single capital letter («U.S. forces»).
SENT_END_RE = re.compile(r"(?<!\b[A-Z])[.!؟?؛](?=\s|$)")


def last_sentence_end(text: str, limit: int) -> int:
    """Index of the last real sentence-ending character at or before position `limit` (-1 if none)."""
    found = -1
    for match in SENT_END_RE.finditer(text):
        if match.start() > limit:
            break
        found = match.start()
    return found


def shorten(text: str, cap: int) -> str:
    """Shorten to at most ~cap characters WITHOUT cutting a word or a number: at a real sentence end if there is
    one, otherwise at a space with «…»."""
    text = (text or "").strip()
    if len(text) <= cap:
        return text
    cut = last_sentence_end(text, cap)
    if cut >= 40:
        return text[:cut + 1].rstrip()
    space = text[:cap + 1].rfind(" ")
    if space >= 40:
        return text[:space].rstrip(" ،,;:-–—") + "…"
    space = text.find(" ", cap)
    return (text[:space].rstrip(" ،,;:-–—") + "…") if space > 0 else text
