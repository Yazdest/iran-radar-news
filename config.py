"""Configuration for IRAN RADAR. Only the Telegram sources selected by the owner are polled."""
import os
import re


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


BOT_TOKEN = _env("TELEGRAM_BOT_TOKEN")
CHANNEL = _env("TELEGRAM_CHANNEL", "@RadarIranNews")
SIGNATURE = _env("CHANNEL_SIGNATURE", "@RadarIranNews")
CHANNEL_JOIN_URL = _env("CHANNEL_JOIN_URL", "https://t.me/RadarIranNews")
# Optional: chat id of the owner. Receives a short alert when a source channel stops
# responding or when a story keeps failing to publish. Leave empty to disable alerts.
ADMIN_CHAT_ID = _env("ADMIN_CHAT_ID")
# At most one «AI rewrite failed» alert per this many minutes (a dead API key must not message you every run).
ADMIN_ALERT_COOLDOWN_MINUTES = int(_env("ADMIN_ALERT_COOLDOWN_MINUTES", "30"))

GROQ_API_KEY = _env("GROQ_API_KEY")
OPENROUTER_API_KEY = _env("OPENROUTER_API_KEY")
# Sent to OpenRouter as HTTP-Referer (was hard-coded to a personal GitHub URL).
OPENROUTER_REFERER = _env("OPENROUTER_REFERER", CHANNEL_JOIN_URL)
# Comma separated, tried in order. A model that answers "404 not found" is skipped for the rest of the run.
# qwen/qwen3.8-27b is a Groq *preview* model (may be withdrawn without notice), so a production model is the last resort.
GROQ_MODELS = [m.strip() for m in _env(
    "GROQ_MODELS", "openai/gpt-oss-120b,qwen/qwen3.8-27b,llama-3.3-70b-versatile").split(",") if m.strip()]

POLL_SECONDS = int(_env("POLL_SECONDS", "30"))
RUN_MINUTES = float(_env("RUN_MINUTES", "0"))
MAX_AGE_MINUTES = int(_env("MAX_AGE_MINUTES", "360"))
# Spacing between two consecutive posts of the same cycle. Telegram tolerates roughly one
# message per second per channel, so 3 seconds is fast and safe.
PUBLISH_INTERVAL_SECONDS = max(1, int(_env("PUBLISH_INTERVAL_SECONDS", "3")))
# Upper bound of stories rewritten/published in one cycle (the rest is handled by the next cycle).
MAX_PER_CYCLE = max(1, int(_env("MAX_PER_CYCLE", "12")))
# AI requests running in parallel. Free tiers rate-limit quickly, so keep this low.
AI_WORKERS = max(1, int(_env("AI_WORKERS", "2")))
# Hard time budget for rewriting ONE story (all models/retries together). Without it a bad provider day
# could keep a single story busy for minutes and push the whole run past the workflow timeout.
ITEM_BUDGET_SECONDS = max(10, int(_env("ITEM_BUDGET_SECONDS", "60")))
# When the saved state is missing (cache evicted) only stories newer than this are published,
# so the channel is not flooded with old news.
FRESH_START_MAX_AGE_MINUTES = int(_env("FRESH_START_MAX_AGE_MINUTES", "60"))
# A new story is compared only with stories published during this window.
DEDUP_WINDOW_HOURS = float(_env("DEDUP_WINDOW_HOURS", "8"))
# Event-based duplicate rule (works across Persian/English paraphrases): same city + same kind of event
# (explosion / air-defence / strike ...) within this many minutes = the same event. 0 disables the rule.
EVENT_DEDUP_MINUTES = int(_env("EVENT_DEDUP_MINUTES", "120"))
# Concept-based duplicate rule (statements, diplomacy, economy, any language): same actors + same kind of news
# within this many minutes = the same story. 0 disables the rule.
CONCEPT_DEDUP_MINUTES = int(_env("CONCEPT_DEDUP_MINUTES", "180"))
# After this many failed attempts (AI or Telegram) a story is dropped instead of retried forever.
MAX_FAILS = max(1, int(_env("MAX_FAILS", "5")))
# Alert the admin after this many consecutive polls in which a source returned nothing usable.
CHANNEL_ALERT_AFTER = max(1, int(_env("CHANNEL_ALERT_AFTER", "20")))
BOOTSTRAP = _env("BOOTSTRAP", "0") == "1"
DRY_RUN = _env("DRY_RUN", "0") == "1"
# Machine translation (Google/MyMemory) is used for NON-Persian stories when every AI engine failed.
ALLOW_FALLBACK = _env("ALLOW_FALLBACK", "1") == "1"
# When every AI engine failed and the story is PERSIAN, Google Translate cannot help directly (nothing to translate).
# With this switch on, the text is translated Persian -> English -> Persian, which gives a re-worded Persian version,
# so no story stays unpublished. "0" = old behaviour (urgent: short original text; others: retry later).
ALLOW_PERSIAN_ROUNDTRIP = _env("ALLOW_PERSIAN_ROUNDTRIP", "1") == "1"

# --- length limits (characters). They are SOFT: text is only ever shortened by dropping WHOLE sentences,
# never in the middle of a sentence; a single sentence longer than the limit is kept complete.
TITLE_MAX_CHARS = int(_env("TITLE_MAX_CHARS", "120"))
BODY_MAX_CHARS = int(_env("BODY_MAX_CHARS", "450"))
BODY_MAX_CHARS_HIGH = int(_env("BODY_MAX_CHARS_HIGH", "650"))   # high-impact stories
STATE_FILE = _env("STATE_FILE", "state/seen.json")

# --- trust / quality switches -------------------------------------------------------------------
# Owner rule: statements by US/Israeli officials about Iran are urgent. "1" = the old, very broad rule
# (any US/Israel + Iran + "said/announced" text). "0" (default) = named officials (Trump, Rubio, Netanyahu...)
# with any statement verb, and generic US/Israel mentions only when the text is a threat/warning.
URGENT_ANY_STATEMENT = _env("URGENT_ANY_STATEMENT", "0") == "1"
# Non-urgent posts are sent without a phone notification; only breaking / high-impact posts make noise.
SILENT_NON_URGENT = _env("SILENT_NON_URGENT", "1") == "1"
# What to do when Telegram may or may not have received a message (read timeout, process killed mid-send):
# "skip" = never risk a duplicate (default), "retry" = prefer a possible duplicate over a lost story.
AMBIGUOUS_SEND_POLICY = _env("AMBIGUOUS_SEND_POLICY", "skip").lower()

# Channels whose name is printed at the very end of the news («منبع: ...»). Key = channel id (lower-case),
# value = the label shown to readers. Every other channel stays anonymous (a named outlet that the news text
# itself cites, e.g. Reuters, is of course kept).
CREDITED_SOURCES = {
    "wfwitness": "wfwitness",
    "entekhab_ir": "خبرگزاری انتخاب",
    "eskannews_com": "اسکان نیوز",
}
# Source images are re-posted with the news, except for these channels (photos only; videos have their own rule).
NO_PHOTO_SOURCES = {"entekhab_ir"}
# Videos are never re-uploaded from these channels.
NO_VIDEO_SOURCES: set[str] = set()
# Priority news = a screenshot/image of a statement or tweet by Trump / US officials / Iranian officials,
# or an image-carrying report of Israeli media. "1" = the post must carry an image to get priority.
PRIORITY_REQUIRES_PHOTO = _env("PRIORITY_REQUIRES_PHOTO", "1") == "1"


def source_key(source: str) -> str:
    return (source or "").casefold().lstrip("@")


def photo_allowed(source: str) -> bool:
    return source_key(source) not in NO_PHOTO_SOURCES


def video_allowed(source: str) -> bool:
    return source_key(source) not in NO_VIDEO_SOURCES


# The only source channels. Add/remove channels here when the owner requests it.
TELEGRAM_SOURCES = [
    {"channel": "ScopeHQ", "strip_lines": []},
    {"channel": "entekhab_ir", "strip_lines": []},
    {"channel": "P_raetorio", "strip_lines": []},
    {"channel": "iran_jahan_darlahze", "strip_lines": []},
    {"channel": "eskannews_com", "strip_lines": []},
    {"channel": "Minas_Tirith2024", "strip_lines": []},
    # English-language source: a post is eligible when it carries the Iran flag or names Iran/Tehran/IRGC.
    # Remove "require_iran_flag" to accept every relevant post of this channel.
    {"channel": "wfwitness", "strip_lines": [], "require_iran_flag": True},
]


def redact(text) -> str:
    """Remove secrets from anything that is about to be printed or sent (requests puts the full URL,
    including /bot<TOKEN>/, into its exception messages)."""
    value = str(text)
    for secret in (BOT_TOKEN, GROQ_API_KEY, OPENROUTER_API_KEY):
        if secret and len(secret) > 6:
            value = value.replace(secret, "***")
    return value


# --- Persian word-boundary helper ---------------------------------------------------------------
# Python's \b does not help with Persian affixes, and plain substring matching made «جنگ» match «جنگل»,
# «ریال» match «سریال», «طلا» match «اطلاعیه»/«طلاق», «ارز» match «ارزیابی». fa() requires that the term is
# not glued to other Persian letters in front, and is followed only by a common suffix (ها، های، ی، یی، ات، ان، ای)
# or by a non-letter such as space, punctuation or the half-space (ZWNJ).
_FA_LETTERS = "ء-يٱ-ۓ"
_FA_SUFFIX = "(?:ها|های|ی|یی|ات|ان|ای)?"


def fa(pattern: str, suffix: bool = True) -> str:
    return rf"(?<![{_FA_LETTERS}])(?:{pattern}){_FA_SUFFIX if suffix else ''}(?![{_FA_LETTERS}])"


# Content scope: war/security, Iran-US-Israel positions, negotiations and macroeconomy.
_FA_RELEVANT = [
    # war / security
    "جنگ", "حمله", "حملات", "تهاجم", "موشک", "پهپاد", "پدافند", r"مقابله\s*هوایی", r"دفاع\s*هوایی", "رادار",
    "جنگنده", "رهگیری", "شلیک", "بمباران", "انفجار", r"عملیات\s*نظامی", "درگیری", "تلافی", r"تشدید\s*تنش",
    "آژیر", "کشته", "زخمی", "ناو", "ناوگان", "ناوشکن", "زیردریایی", r"پایگاه\s*(?:هوایی|نظامی)", "سنتکام",
    "پنتاگون", "حوثی", "حزب.?الله", "نفتکش",
    # diplomacy / nuclear
    "آتش.?بس", "مذاکر(?:ه|ات)", "گفت.?وگو", "توافق", r"میز\s*مذاکره", "تحریم", "هسته.?ای", "غنی.?سازی",
    r"تنگه\s*هرمز",
    # people / institutions
    "ترامپ", "روبیو", "نتانیاهو", "کاتس", "هگست", "ونس", r"ارتش\s*اسرائیل", "سپاه", "عراقچی", "پزشکیان",
    "خامنه.?ای",
    # generic words count ONLY next to a party to the conflict. (The old pattern also listed them on their own,
    # which made the context rules below pointless and let any «تصمیم»/«هشدار» through.)
    r"(?:ایران|آمریکا|اسرائیل|واشنگتن|تل.?آویو).{0,35}(?:موضع|اظهارات|هشدار|تهدید|بیانیه|تصمیم)",
    r"(?:موضع|اظهارات|هشدار|تهدید|بیانیه|تصمیم).{0,35}(?:ایران|آمریکا|اسرائیل|واشنگتن|تل.?آویو)",
    # economy
    "دلار", r"نرخ\s*ارز", "تومان", "ریال", "تورم", r"شاخص\s*قیمت", "نفت", "اوپک", "بنزین", "انرژی", "بورس",
    r"بازار\s*سهام", "طلا", "سکه", "رمزارز", "بودجه", r"رشد\s*اقتصادی", r"تولید\s*ناخالص", "صادرات", "واردات",
    r"قیمت\s*جهانی", r"اقتصاد\s*ایران",
]
_EN_RELEVANT = (
    r"\b(?:wars?|attack(?:s|ed|ing)?|air\s*strikes?|strikes?|struck|missiles?|drones?|air\s*defen[cs]e|"
    r"explosions?|blasts?|shelling|bombing|sirens?|intercept\w*|fighter\s*jets?|radar|"
    r"military\s+operations?|retaliat\w*|escalat\w*|cease-?fire|negotiat\w*|talks|agreements?|deals?|"
    r"sanction\w*|nuclear|enrichment|hormuz|trump|rubio|netanyahu|hegseth|vance|"
    r"iran(?:ian)?|tehran|israel(?:i)?|idf|irgc|pentagon|centcom|hezbollah|houthis?|"
    r"dollar|rial|inflation|oil\s+prices?|opec|energy|stock\s+market|economic\s+data|gdp|budget|"
    r"exports?|imports?|gold|cryptocurrency)\b"
)
RELEVANT_RE = re.compile(fa("|".join(_FA_RELEVANT)) + "|" + _EN_RELEVANT, re.I)

BREAKING_RE = re.compile(
    fa(r"حمله\s*موشکی|حمله\s*هوایی|حمله\s*پهپادی|حمله\s*آغاز|انفجار|اصابت\s*موشک|کشته\s*شدن|ترور|اعلام\s*جنگ|"
       r"بمباران|آژیر|رهگیری|شلیک\s*موشک|فعال\s*شدن\s*پدافند|پدافند.{0,25}فعال")
    + r"|\b(?:air\s*strikes?|missile\s+strikes?|explosions?|blasts?|assassinat\w*|killed|declares?\s+war|"
      r"breaking|just\s+in|sirens?|intercept\w*|air\s*defen[cs]e)\b",
    re.I,
)

# Used by the duplicate detector: two similar headlines that name DIFFERENT places are different events.
# (canonical name, regex) — Persian and English spellings share one canonical name.
PLACE_PATTERNS = [
    (name, re.compile(rx, re.I)) for name, rx in [
        ("tehran", r"تهران|tehran"), ("isfahan", r"اصفهان|isfahan|esfahan"), ("tabriz", r"تبریز|tabriz"),
        ("shiraz", r"شیراز|shiraz"), ("mashhad", r"مشهد|mashhad"), ("ahvaz", r"اهواز|ahvaz"),
        ("karaj", r"کرج|karaj"), ("qom", r"\bقم\b|\bqom\b"), ("kermanshah", r"کرمانشاه|kermanshah"),
        ("urmia", r"ارومیه|urmia"), ("rasht", r"رشت|rasht"), ("zahedan", r"زاهدان|zahedan"),
        ("bandarabbas", r"بندر\s?عباس|bandar\s?abbas"), ("bushehr", r"بوشهر|bushehr"),
        ("yazd", r"یزد|yazd"), ("kerman", r"\bکرمان\b|\bkerman\b"), ("hamadan", r"همدان|hamadan"),
        ("arak", r"اراک|\barak\b"), ("sanandaj", r"سنندج|sanandaj"), ("zanjan", r"زنجان|zanjan"),
        ("qazvin", r"قزوین|qazvin"), ("ilam", r"\bایلام\b|\bilam\b"), ("gorgan", r"گرگان|gorgan"),
        ("ardabil", r"اردبیل|ardabil"), ("natanz", r"نطنز|natanz"), ("fordow", r"فردو|fordow"),
        ("kharg", r"خارک|kharg"), ("chabahar", r"چابهار|chabahar"), ("qeshm", r"قشم|qeshm"),
        ("haifa", r"حیفا|haifa"), ("telaviv", r"تل\s?آویو|tel\s?aviv"), ("jerusalem", r"اورشلیم|بیت\s?المقدس|jerusalem"),
        ("beirut", r"بیروت|beirut"), ("damascus", r"دمشق|damascus"), ("baghdad", r"بغداد|baghdad"),
        ("sanaa", r"صنعا|sanaa"), ("gaza", r"غزه|gaza"), ("rafah", r"رفح|rafah"),
        ("hormuz", r"هرمز|hormuz"), ("dubai", r"دبی|dubai"), ("doha", r"دوحه|doha"),
        ("muscat", r"مسقط|\bعمان\b|muscat|\boman\b"), ("geneva", r"ژنو|geneva"), ("vienna", r"وین|vienna"),
        ("riyadh", r"ریاض|riyadh"), ("istanbul", r"استانبول|istanbul"), ("cairo", r"قاهره|cairo"),
        ("moscow", r"مسکو|moscow"), ("beijing", r"پکن|beijing"), ("islamabad", r"اسلام\s?آباد|islamabad"),
        ("ankara", r"آنکارا|ankara"), ("abudhabi", r"ابوظبی|abu\s?dhabi"), ("manama", r"منامه|manama"),
        ("london", r"لندن|london"), ("paris", r"پاریس|paris"), ("berlin", r"برلین|berlin"),
        ("newyork", r"نیویورک|new\s?york"), ("washington", r"واشنگتن|washington"),
    ]
]

# Canonical "what happened" classes for the event-based duplicate rule (Persian + English share a name).
ACTION_PATTERNS = [
    (name, re.compile(rx, re.I)) for name, rx in [
        ("explosion", fa(r"انفجار|منفجر") + r"|\b(?:explosions?|blasts?|exploded)\b"),
        ("airdefense", fa(r"پدافند|دفاع\s*هوایی|رهگیری|آژیر") + r"|\b(?:air\s*defen[cs]e|intercept\w*|sirens?)\b"),
        ("strike", fa(r"حمله|حملات|بمباران|اصابت") + r"|\b(?:air\s*strikes?|strikes?|struck|attack\w*|bombing|shelling)\b"),
        ("missile", fa(r"موشک") + r"|\bmissiles?\b"),
        ("drone", fa(r"پهپاد") + r"|\bdrones?\b"),
        ("fire", fa(r"آتش.?سوزی") + r"|\bfire\b"),
    ]
]


# ---- concept vocabulary for the duplicate detector --------------------------------------------------------------
# Every concept has ONE canonical name for its Persian and English spellings, so a Persian rewrite and an English
# source of the same story share the same concepts even when they share no word. kind: "entity" (who / which
# country) or "topic" (what kind of news).
def _concept(name: str, kind: str, fa_rx: str = "", en_rx: str = ""):
    parts = []
    if fa_rx:
        parts.append(fa(fa_rx))
    if en_rx:
        parts.append(r"\b(?:" + en_rx + r")\b")
    return (name, kind, re.compile("|".join(parts), re.I))


CONCEPT_PATTERNS = [
    # --- entities
    _concept("iran", "entity", r"ایران|جمهوری\s*اسلامی|تهران", r"iran(?:ian)?s?|tehran"),
    _concept("usa", "entity", r"آمریکا|امریکا|ایالات\s*متحده|واشنگتن|کاخ\s*سفید|پنتاگون|سنتکام",
             r"u\.s|usa|united\s+states|americans?|america|washington|white\s+house|pentagon|centcom"),
    _concept("israel", "entity", r"اسرائیل|صهیونیست|تل\s*آویو|موساد", r"israel(?:i|is)?|idf|mossad|tel\s*aviv"),
    _concept("trump", "entity", r"ترامپ", r"trump"),
    _concept("netanyahu", "entity", r"نتانیاهو", r"netanyahu"),
    _concept("araghchi", "entity", r"عراقچی", r"araghchi"),
    _concept("pezeshkian", "entity", r"پزشکیان", r"pezeshkian"),
    _concept("khamenei", "entity", r"خامنه\s*ای|رهبر\s*انقلاب", r"khamenei"),
    _concept("rubio", "entity", r"روبیو", r"rubio"),
    _concept("hegseth", "entity", r"هگست", r"hegseth"),
    _concept("vance", "entity", r"ونس", r"vance"),
    _concept("witkoff", "entity", r"ویتکاف", r"witkoff"),
    _concept("lebanon", "entity", r"لبنان", r"lebanon|lebanese"),
    _concept("hezbollah", "entity", r"حزب\s*الله", r"hezbollah|hizbollah"),
    _concept("houthi", "entity", r"حوثی", r"houthis?"),
    _concept("iraq", "entity", r"عراق", r"iraq|iraqi"),
    _concept("syria", "entity", r"سوریه", r"syria|syrian"),
    _concept("yemen", "entity", r"یمن", r"yemen"),
    _concept("gaza", "entity", r"غزه|حماس", r"gaza|hamas"),
    _concept("saudi", "entity", r"عربستان|سعودی", r"saudi"),
    _concept("uae", "entity", r"امارات", r"uae|emirates|emirati"),
    _concept("qatar", "entity", r"قطر", r"qatar"),
    _concept("russia", "entity", r"روسیه|پوتین", r"russia|russian|putin|kremlin"),
    _concept("china", "entity", r"چین", r"china|chinese|beijing"),
    _concept("europe", "entity", r"اروپا|اتحادیه\s*اروپا|اروپایی", r"europe|european|\beu\b"),
    _concept("un", "entity", r"سازمان\s*ملل|شورای\s*امنیت", r"united\s+nations|security\s+council|\bun\b"),
    _concept("iaea", "entity", r"آژانس(?:\s*بین\s*المللی\s*انرژی\s*اتمی)?|گروسی", r"iaea|grossi"),
    _concept("irgc", "entity", r"سپاه", r"irgc|revolutionary\s+guards?"),
    _concept("turkey", "entity", r"ترکیه", r"turkey|turkiye|turkish"),
    _concept("pakistan", "entity", r"پاکستان", r"pakistan"),
    # --- topics
    _concept("attack", "topic", r"حمل(?:ه|ات)|هجوم|بمباران", r"attack\w*|strikes?|struck|bomb\w*|raids?"),
    _concept("missile", "topic", r"موشک", r"missiles?"),
    _concept("drone", "topic", r"پهپاد", r"drones?|uavs?"),
    _concept("explosion", "topic", r"انفجار|منفجر", r"explosions?|blasts?|exploded"),
    _concept("airdefense", "topic", r"پدافند|دفاع\s*هوایی|رهگیری|آژیر", r"air\s*defen[cs]e|intercept\w*|sirens?"),
    _concept("ceasefire", "topic", r"آتش\s*بس", r"cease-?fire|truce"),
    _concept("talks", "topic", r"مذاکر(?:ه|ات)|گفت\s*و\s*گو|دیپلماسی|دیپلماتیک", r"talks|negotiat\w*|diplomatic|diplomacy"),
    _concept("sanctions", "topic", r"تحریم", r"sanctions?"),
    _concept("nuclear", "topic", r"هسته\s*ای|غنی\s*سازی|اورانیوم", r"nuclear|enrichment|uranium"),
    _concept("oil", "topic", r"نفت|اوپک|برنت", r"oil|crude|opec|brent"),
    _concept("forex", "topic", r"دلار|نرخ\s*ارز|ارز|ریال|تومان|یورو", r"dollars?|rial|currency|euro"),
    _concept("gold", "topic", r"طلا|سکه", r"gold"),
    _concept("inflation", "topic", r"تورم", r"inflation"),
    _concept("stocks", "topic", r"بورس|بازار\s*سهام|شاخص\s*کل", r"stock\s+market|stocks|equities"),
    _concept("killed", "topic", r"کشته|جان\s*باخت|کشته\s*شدن", r"killed|dead|deaths?|fatalit\w*|casualt\w*"),
    _concept("wounded", "topic", r"زخمی|مجروح", r"injur\w*|wounded"),
    _concept("warn", "topic", r"هشدار|تهدید|ضرب\s*الاجل", r"warn\w*|threat\w*|ultimatum"),
    _concept("shipping", "topic", r"نفتکش|کشتی|ناوگان|ناو|ناوشکن", r"tankers?|vessels?|ships?|navy|naval|fleet"),
    _concept("assassination", "topic", r"ترور", r"assassinat\w*"),
    _concept("call", "topic", r"تماس\s*تلفنی|گفت\s*و\s*گوی\s*تلفنی", r"phone\s+call|telephone|spoke\s+by\s+phone"),
    _concept("meeting", "topic", r"دیدار|ملاقات|نشست|اجلاس", r"meeting|meets|met\s+with|summit"),
    _concept("deal", "topic", r"توافق|قرارداد", r"agreement|deal|accord"),
    _concept("arrest", "topic", r"بازداشت|دستگیر", r"arrest\w*|detain\w*"),
    _concept("earthquake", "topic", r"زلزله|زمین\s*لرزه", r"earthquake|quake"),
    # --- polarity topics: «accepted» and «rejected» are NEVER the same story
    _concept("reject", "polarity", r"رد\s*کرد|رد\s*شد|رد\s*می|نپذیرفت|لغو", r"reject\w*|cancel\w*|refus\w*|withdr[ae]w\w*|declin\w*"),
    _concept("accept", "polarity", r"پذیرفت|موافقت|از\s*سر\s*گرفت|ازسرگیری", r"accept\w*|agree[ds]?|approv\w*|resum\w*"),
]
