import calendar
import re
from collections.abc import Iterable
from datetime import date, timedelta


# Checks of a request that need no model: what the tool can see by itself and the salesperson reads under «Zu prüfen» (Tim, 28.12.2026,
# after 50 test requests with missing or contradicting details).

# How the request wants the logo (values of the field «veredelung_verfahren») and the names the shop has for these techniques.
FINISHING_KINDS = {
    "Druck": re.compile(r"druck|print|transfer|sublimation|euroskala|flock", re.IGNORECASE),
    "Gravur": re.compile(r"grav|laser", re.IGNORECASE),
    "Stick": re.compile(r"stick(?!ers?\b)", re.IGNORECASE),
    "Prägung": re.compile(r"präg|emboss", re.IGNORECASE),
    "Etikette": re.compile(r"etikett|label|sticker|doming|patch|badge", re.IGNORECASE),
}
# An article whose name already says the print is part of it.
PRINT_INCLUDED = re.compile(r"druck|customi[sz]ed|custom made|individuell|personalisi", re.IGNORECASE)

TEXTILE_WORDS = re.compile(
    r"shirt|polo|hoodie|pulli|pullover|sweat|jacke|weste|fleece|softshell|hemd|bluse|trikot|kapuzen|textil", re.IGNORECASE
)
# Articles of textile without sizes («Fleecedecke», «Decke aus Fleece», «Textiltasche»).
NOT_WORN = re.compile(
    r"[\w-]{0,40}(?:decke|tasche|beutel|rucksack|tuch|kissen|lanyard|blanket|bag)\w*(?:\s+(?:aus|in|of|en)\s+[\w-]+)?", re.IGNORECASE
)

SIZE = r"(?:\d{0,2}X{0,4}[SML]|\d{2,3}(?:/\d{2,3})?)"
SIZE_COUNT = re.compile(rf"(?<![\w.,/])(\d{{1,6}})\s?[x×]?\s{{1,3}}{SIZE}(?![\w/]|[.,]\d)", re.IGNORECASE)
# «S: 10, M: 25»
COUNT_AFTER_SIZE = re.compile(rf"(?<![\w.,/]){SIZE}\s?[:=]\s?(\d{{1,6}})(?![\w/]|[.,]\d)", re.IGNORECASE)

MONTHS = {
    1: ("januar", "jänner", "january", "janvier", "gennaio"),
    2: ("februar", "february", "février", "fevrier", "febbraio"),
    3: ("märz", "maerz", "march", "mars", "marzo"),
    4: ("april", "avril", "aprile"),
    5: ("mai", "may", "maggio"),
    6: ("juni", "june", "juin", "giugno"),
    7: ("juli", "july", "juillet", "luglio"),
    8: ("august", "août", "aout", "agosto"),
    9: ("september", "septembre", "settembre"),
    10: ("oktober", "october", "octobre", "ottobre"),
    11: ("november", "novembre"),
    12: ("dezember", "december", "décembre", "decembre", "dicembre"),
}
MONTH_NUMBERS = {name: number for number, names in MONTHS.items() for name in names}
MONTH_WORDS = "|".join(sorted(MONTH_NUMBERS, key=len, reverse=True))
ISO_DATE = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
SWISS_DATE = re.compile(r"\b(\d{1,2})\.\s?(\d{1,2})\.(?:\s?(\d{4}|\d{2})\b)?")
NAMED_DATE = re.compile(
    rf"\b(?:(\d{{1,2}})\.?\s+(?:de\s+)?|(anfang|début|debut|early|inizio|mitte|mi-|mid[- ]|metà|ende|fin|end of|late|fine)\s*)?({MONTH_WORDS})\b"
    r"(?:\s+(\d{4}))?",
    re.IGNORECASE,
)
EARLY = ("anfang", "début", "debut", "early", "inizio")
MIDDLE = ("mitte", "mi-", "mid", "metà")
NEAR_DAYS = {
    0: re.compile(r"\b(heute|today|aujourd'hui|oggi)\b", re.IGNORECASE),
    1: re.compile(r"(?<!am )\b(morgen|tomorrow|demain|domani)\b", re.IGNORECASE),
    2: re.compile(r"\b(übermorgen|dopodomani|après-demain)\b", re.IGNORECASE),
}
END_OF_WEEK = re.compile(
    r"\b(ende (?:der |dieser )?woche|diese woche|this week|end of (?:the )?week|cette semaine|questa settimana)\b", re.IGNORECASE
)
CALENDAR_WEEK = re.compile(r"\bKW\s?(\d{1,2})\b", re.IGNORECASE)
SPAN = re.compile(r"(?<!\d)(\d{1,3})\s{0,3}(tag|day|jour|giorn|woche|week|semaine|settiman|monat|month|mois|mes)", re.IGNORECASE)
NUMBER_WORDS = {
    word: str(number)
    for number, word in enumerate(
        ("ein", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun", "zehn", "elf", "zwölf"), start=1
    )
}
NUMBER_WORD = re.compile(rf"\b({'|'.join(NUMBER_WORDS)})(?:e[rnms]?)?\b", re.IGNORECASE)
SPAN_DAYS = {
    "tag": 1,
    "day": 1,
    "jour": 1,
    "giorn": 1,
    "woche": 7,
    "week": 7,
    "semaine": 7,
    "settiman": 7,
    "monat": 30,
    "month": 30,
    "mois": 30,
}
# A mail full of invented numbers must not keep the tool busy.
MAX_NUMBERS = 10
MAX_MONEY_CHARS = 200
# Currencies the tool has no rate for: named as such, so an amount in them never counts as francs.
OTHER_CURRENCY = re.compile(r"\b(?:JPY|CNY|SEK|NOK|DKK|PLN|CZK|HUF|TRY|CAD|AUD|INR)\b")
NUMBER_LIKE_OWN = re.compile(r"(?<![\w./-])\d{2,4}_\d{3,6}(?![\w-])")
# An earlier order the customer names, with its number («Auftrag 24311111», «commande 24311111») or without («wie letztes Jahr»).
EARLIER_NUMBER = re.compile(
    r"\b(?:auftrag|bestellung|offerte|angebot|rechnung|commande|offre|order|quote|ordine|offerta)[a-z]{0,12}[\s:.(#-]{0,4}(?:nr|no|n°|nummer)?[\s:.(#-]{0,4}"
    r"((?:[A-Z]{1,3}-?)?\d{6,})",
    re.IGNORECASE,
)
EARLIER_ORDER = re.compile(
    r"\bwie (?:beim |das )?letzt\w+ (?:jahr|mal)|nachbestell|même commande|année dernière|same (?:order )?as last|last (?:year|time)|anno scorso",
    re.IGNORECASE,
)
WORD = re.compile(r"[^\W\d_]{6,}")
CURRENCIES = {"€": "EUR", "$": "USD", "£": "GBP", "EUR": "EUR", "USD": "USD", "GBP": "GBP", "DOLLAR": "USD", "PFUND": "GBP"}
CURRENCY_WORD = r"CHF|SFR|FRANKEN|FRANCS?|FRANCHI|FR|EUROS?|EUR|USD|DOLLARS?|GBP|PFUND|[€$£]"
MONEY = re.compile(
    rf"(?<![\d.,])(?:({CURRENCY_WORD})\.?\s{{0,3}})?(\d{{1,3}}(?:['’\u00a0\u202f .,]\d{{3}}){{1,3}}(?!\d)|\d{{1,9}})(?:[.,](\d{{1,2}})(?!\d))?"
    rf"(?:[.,]?[-–—]{{1,2}})?\s{{0,3}}(?:({CURRENCY_WORD})(?![^\W\d_]))?",
    re.IGNORECASE,
)


# A textile to wear, which comes in sizes.
def is_worn(article: str) -> bool:
    return TEXTILE_WORDS.search(NOT_WORN.sub(" ", article)) is not None


# The pieces the sizes of a position add up to («10 S | 25 M | 25 L»); 0 when the text names no sizes with quantities.
def sizes_total(text: str) -> int:
    lines = [line for line in text.splitlines() if ":" not in line or COUNT_AFTER_SIZE.search(line)]
    counts = [int(count) for line in lines for count in SIZE_COUNT.findall(line)]
    if len(counts) < 2:
        counts = [int(count) for line in lines for count in COUNT_AFTER_SIZE.findall(line)]
    return sum(counts) if len(counts) >= 2 else 0


# The first day the wish of the customer names («2027-01-08», «Mitte Februar», «per domani», «in 3 Wochen», «KW 5»); a month counts to its
# last day. None when the text names none («Saisoneröffnung», «so schnell wie möglich»).
def wish_date(text: str, today: date) -> date | None:
    found = [day for year, month, day_of_month in ISO_DATE.findall(text) if (day := _day(int(year), int(month), int(day_of_month)))]
    rest = ISO_DATE.sub(" ", text)
    for day_of_month, month, year in SWISS_DATE.findall(rest):
        found += _dated(int(day_of_month), int(month), year, today)
    rest = SWISS_DATE.sub(" ", rest)
    for day_of_month, part, name, year in NAMED_DATE.findall(rest):
        month = MONTH_NUMBERS[name.casefold()]
        part = part.casefold().strip()
        if day_of_month:
            found += _dated(int(day_of_month), month, year, today)
            continue
        last = calendar.monthrange(int(year) if year else _next_year(month, today), month)[1]
        number = 10 if part in EARLY else 15 if part and part.startswith(MIDDLE) else last
        found += _dated(number, month, year, today)
    if found:
        return min(found)
    for days, pattern in sorted(NEAR_DAYS.items(), reverse=True):
        if pattern.search(text):
            return today + timedelta(days=days)
    if END_OF_WEEK.search(text):
        return today + timedelta(days=(4 - today.weekday()) % 7)
    if week := CALENDAR_WEEK.search(text):
        number = int(week.group(1))
        year = today.year if number >= today.isocalendar().week else today.year + 1
        try:
            return date.fromisocalendar(year, number, 5)
        except ValueError:
            return None
    counted = NUMBER_WORD.sub(lambda match: NUMBER_WORDS[match.group(1).casefold()], text)
    spans = [int(count) * SPAN_DAYS.get(unit.casefold(), 30) for count, unit in SPAN.findall(counted)]
    return today + timedelta(days=max(spans)) if spans and max(spans) < 1000 else None


# The amount and its currency («CHF 4.20», «1'500 Franken», «€ 3,90», «1500.–»); without a currency it is CHF. None without an amount.
def money(text: str) -> tuple[float, str] | None:
    found = list(MONEY.finditer(text[:MAX_MONEY_CHARS]))
    match = next((match for match in found if match.group(1) or match.group(4)), found[0] if found else None)
    if match is None:
        return None
    amount = float(f"{re.sub(r'[^0-9]', '', match.group(2))}.{match.group(3) or '0'}")
    word = (match.group(1) or match.group(4) or "").upper()
    other = OTHER_CURRENCY.search(text[:MAX_MONEY_CHARS]) if not word else None
    currency = other.group(0) if other else next((code for name, code in CURRENCIES.items() if word.startswith(name)), "CHF")
    return (amount, currency) if amount > 0 else None


# The first day the shop can deliver an order of today: it counts its days from tomorrow on and delivers on no weekend.
def earliest_delivery(days: int, today: date) -> date:
    day = today + timedelta(days=days + 1)
    return day + timedelta(days={5: 2, 6: 1}.get(day.weekday(), 0))


# The wished day and the earliest possible one, when the wish cannot be met; None when it can, lies in the past or names no day.
def late_wish(wish: str, sent: date | None, days: int, today: date) -> tuple[date, date] | None:
    wished = wish_date(wish, sent or today) if wish and days > 0 else None
    if wished is None or wished < today:
        return None
    earliest = earliest_delivery(days, today)
    return (wished, earliest) if earliest > wished else None


# The number of an earlier order the text names, "" when it names one without a number, None when it names none.
def earlier_order(text: str) -> str | None:
    number = EARLIER_NUMBER.search(text)
    if number is not None:
        return number.group(1)
    return "" if EARLIER_ORDER.search(text) else None


# Whether the technique the position is priced with is another kind than the request wants; an unknown technique name says nothing.
def is_other_finishing(wanted: str, technique: str) -> bool:
    kinds = {kind for kind, pattern in FINISHING_KINDS.items() if pattern.search(technique)}
    return wanted in FINISHING_KINDS and bool(kinds) and wanted not in kinds


# Numbers of the text written like the shop's own ones («100_0268»), once each.
def numbers_like_own(text: str) -> list[str]:
    return list(dict.fromkeys(NUMBER_LIKE_OWN.findall(text)))[:MAX_NUMBERS]


# The numbers that differ from the given one in one place: a digit too many, too few, another one or two swapped.
def similar_numbers(number: str, known: Iterable[str]) -> list[str]:
    return [other for other in known if abs(len(other) - len(number)) <= 1 and other != number and _one_apart(number, other)]


# Whether the text names the article by a longer word of its name («Taschenschirme» for «Taschenschirm 8 Segmente»).
def names_article(text: str, article_name: str) -> bool:
    words = [word.casefold() for word in WORD.findall(text)]
    return any(word.startswith(part) or part.startswith(word) for part in map(str.casefold, WORD.findall(article_name)) for word in words)


def _one_apart(first: str, second: str) -> bool:
    start = next((index for index, (a, b) in enumerate(zip(first, second, strict=False)) if a != b), min(len(first), len(second)))
    a, b = first[start:], second[start:]
    return a[1:] == b[1:] or a[1:] == b or a == b[1:] or (len(a) > 1 and len(b) > 1 and (a[1], a[0], a[2:]) == (b[0], b[1], b[2:]))


# Without a year the next such day; one just passed is taken as passed, not as next year's.
def _dated(day: int, month: int, year: str, today: date) -> list[date]:
    number = (int(year) + (2000 if len(year) == 2 else 0)) if year else _next_year(month, today)
    found = _day(number, month, day)
    return [found] if found else []


def _next_year(month: int, today: date) -> int:
    return today.year if month >= today.month else today.year + 1


def _day(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None
