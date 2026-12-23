import re
from collections.abc import Iterable

from auto_quote.models.quote import Quote, QuoteLine, QuoteLineType


# Article texts of a quote in the structure and spelling of bb's quote guide (chapter on the RPA article texts): title, then directly
# (Tim, 08.12.2026: no blank line after the title) one «Label: value» line per attribute in a fixed order, colours, sizes and packaging
# written the same way for every source. Catalogue, shop and supplier texts go through offer_text when they become the text of a quote
# position, so all of them read alike. Colours, material, details, packaging and finishing are mandatory; the quote view reports a
# position whose text lacks one of them.

COLOURS_LABEL = "Farben"
MATERIAL_LABEL = "Material"
SIZE_LABEL = "Grösse"
CONTENT_LABEL = "Inhalt"
DETAILS_LABEL = "Details"
PACKAGING_LABEL = "Verpackung"
TEXTILE_SIZE_LABEL = "Grösse Textilien"
FINISHING_LABEL = "Veredelung"
NOTES_LABEL = "Hinweise"
REFILL_LABEL = "Minenfarbe"
# The tools of a knife or multitool, from the shop description (Tim, 10.12.2026).
TOOLS_LABEL = "Werkzeuge"
REFILL_WORD = "Mine"
# A value that names more than one thing: «Blau, Schwarz», «Blau/Rot», «Blau und Rot».
_SEVERAL = re.compile(r"[,/;+&]|\bund\b|\boder\b", re.IGNORECASE)
DELIVERY_LABEL = "Liefertermin"
# Up to this many colours are written out, more only as their number («Farben: 9 Farben»).
MAX_COLOURS_WRITTEN = 6
SIZE_DECIMALS = 2
# Following positions of the same article print only what differs from the first one (guide: «Varianten mit leichten Abweichungen»).
VARIANT_INTRO = "Ausführung wie oben, jedoch:"
# A shop text lists at most a number of colours and then «und 12 weitere» (before 08.12.2026 «und weitere» without the number).
_MORE_COLOURS = re.compile(r"\s+und\s+(\d+\s+)?weitere\s*$")

# Other spellings of a label, as the guide writes it.
_LABELS = {
    "farbe": COLOURS_LABEL,
    "farben": COLOURS_LABEL,
    "material": MATERIAL_LABEL,
    "materialien": MATERIAL_LABEL,
    "grösse": SIZE_LABEL,
    "größe": SIZE_LABEL,
    "groesse": SIZE_LABEL,
    "masse": SIZE_LABEL,
    "maße": SIZE_LABEL,
    "abmessung": SIZE_LABEL,
    "abmessungen": SIZE_LABEL,
    "inhalt": CONTENT_LABEL,
    "volumen": CONTENT_LABEL,
    "fassungsvermögen": CONTENT_LABEL,
    "details": DETAILS_LABEL,
    "verpackung": PACKAGING_LABEL,
}
# Order of the lines (guide: «Erfassungsreihenfolge»); other attributes (product-related ones such as «Grammatur/Gewicht:») come after
# the details and before the packaging.
_ORDER_BEFORE = (COLOURS_LABEL, MATERIAL_LABEL, SIZE_LABEL, CONTENT_LABEL, DETAILS_LABEL)
_ORDER_AFTER = (PACKAGING_LABEL, FINISHING_LABEL, NOTES_LABEL, DELIVERY_LABEL)
# Packaging as the guide names it (Tim, 10.12.2026: the shop's «Karton» is one box per piece, «Verpackung: Einzelkarton»).
_PACKAGING_WORDS = {"karton": "Einzelkarton"}
# Labels whose line goes when it has no value («Details:» without entry); other lines ending in a colon («Das Set enthält:») stay.
_DROPPED_WHEN_EMPTY = {*_ORDER_BEFORE, *_ORDER_AFTER, TEXTILE_SIZE_LABEL}
_LABEL_LINE = re.compile(r"^(?!https?:)([^\W\d][^:]{0,40}):\s*(.*)$")

# Colour families from light to dark as the guide orders them (Weiss, Gelb, Rot, Grün, Blau, Grau, Silber, Schwarz), with the colours
# the guide does not name put in between; a colour belongs to the family of its last keyword («Silbergrau» is grey).
_COLOUR_FAMILIES = (
    ("transparent", "klar", "milchig", "frost"),
    ("weiss", "weiß", "white", "ecru", "natur", "creme", "crème", "offwhite", "elfenbein", "ivory"),
    ("beige", "sand", "greige", "taupe", "champagner"),
    ("gelb", "yellow", "limone", "zitrone", "lemon"),
    ("gold",),
    ("orange", "aprikose", "apricot", "koralle", "coral"),
    ("rot", "red", "bordeaux", "burgund", "burgundy", "kirsch"),
    ("pink", "rosa", "magenta", "fuchsia", "beere"),
    ("violett", "lila", "purple", "aubergine", "flieder", "lavendel"),
    ("grün", "gruen", "green", "oliv", "khaki", "lime", "army", "mint", "aloe", "salbei"),
    ("türkis", "tuerkis", "turquoise", "aqua", "petrol", "cyan"),
    ("blau", "blue", "navy", "marine", "royal", "azur", "denim", "kobalt", "cobalt"),
    ("grau", "grey", "gray", "anthrazit", "charcoal", "ash"),
    ("silber", "silver", "chrom"),
    ("braun", "brown", "cognac", "kupfer", "bronze", "camel", "schoko"),
    ("schwarz", "black"),
)
_LIGHT_WORDS = ("hell", "light", "pastell", "baby")
_DARK_WORDS = ("dunkel", "dark", "navy", "marine", "anthrazit", "bordeaux", "charcoal", "tief", "nacht")

_NUMBER = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)?)(?=(?:\s*(?:cm|mm))?(?![\w.,]))")
_VOLUME = re.compile(r"(\d+(?:[.,]\d+)?)\s*(ml|cl|dl|l|liter)\b", re.IGNORECASE)
_TEXTILE_SIZE_RANGE = re.compile(r"^\s*([0-9]?X{0,3}[SML])\s*(?:-|–|bis|/)\s*([0-9]?X{0,3}[SML])\s*$", re.IGNORECASE)
_EU_COUNTRIES = (
    "Deutschland", "Österreich", "Italien", "Frankreich", "Spanien", "Portugal", "Niederlande", "Belgien", "Luxemburg", "Polen",
    "Tschechien", "Slowakei", "Slowenien", "Ungarn", "Kroatien", "Rumänien", "Bulgarien", "Griechenland", "Dänemark", "Schweden",
    "Finnland", "Irland", "Litauen", "Lettland", "Estland", "Malta", "Zypern", "der EU", "Europa",
)  # fmt: skip
_SWISS = ("der Schweiz", "Schweiz")
MADE_IN_EUROPE = "Made in Europe"
MADE_IN_SWITZERLAND = "Made in Switzerland"


# The text of a quote position in the guide's structure. The title stays as it is; the attribute lines get the guide's labels, spelling
# and order, empty ones are left out. A text with lines other than «Label: value» (e.g. the contents of a gift set) keeps its order.
# Blank lines go, also the one older texts have after the title. Applying it twice changes nothing.
def offer_text(text: str) -> str:
    lines = text.strip().splitlines()
    if len(lines) < 2:
        return text
    body = _details_from_refill([formatted for line in lines[1:] for formatted in _format_line(line.strip())])
    if all(_LABEL_LINE.match(line) for line in body):
        body.sort(key=_rank)
    return "\n".join([lines[0].rstrip(), *body])


# A text without the blank line that texts made before 08.12.2026 have after the title; the PDF and the ERP print them like new ones.
def without_title_gap(text: str) -> str:
    lines = text.splitlines()
    if len(lines) < 3 or lines[1].strip():
        return text
    body = lines[1:]
    while body and not body[0].strip():
        body = body[1:]
    return "\n".join([lines[0], *body])


# A product attribute the request chooses (e.g. «Minenfarbe: Schwarz» in the details) belongs to the article text, before the packaging
# (guide, «Block 7»): it moves there and replaces the article's own line of that label. Returns the article text and the details left.
def with_chosen_attributes(description: str, details: str, labels: Iterable[str]) -> tuple[str, str]:
    known = {label.casefold(): label for label in labels}
    chosen: dict[str, str] = {}
    kept = []
    for line in details.splitlines():
        match = _LABEL_LINE.match(line.strip())
        key = match.group(1).strip().casefold() if match else ""
        if match and match.group(2).strip() and key in known:
            chosen[key] = f"{known[key]}: {_capitalise(match.group(2).strip())}"
        else:
            kept.append(line)
    if not chosen:
        return description, details
    lines = description.splitlines() or [""]
    body = lines[1:]
    if REFILL_LABEL.casefold() in chosen:
        # The details line made from the article's refill colour gives way; offer_text makes it again from the chosen one.
        body = [line for line in body if not line.startswith(f"{DETAILS_LABEL}: {REFILL_WORD} ")]
    details_key = DETAILS_LABEL.casefold()
    if details_key in chosen:
        # Features the model read from the shop description join the article's own details (e.g. «Made in Europe, mit langen
        # Tragegriffen»; Tim, 10.12.2026, R02).
        own = next((line.split(":", 1)[1].strip() for line in body if line.split(":", 1)[0].strip().casefold() == details_key), "")
        added = chosen[details_key].split(":", 1)[1].strip()
        if own and added.casefold() not in own.casefold():
            chosen[details_key] = f"{DETAILS_LABEL}: {own}, {added[:1].lower()}{added[1:]}"
        elif own:
            chosen[details_key] = f"{DETAILS_LABEL}: {own}"
    body = [line for line in body if line.strip() and line.split(":", 1)[0].strip().casefold() not in chosen]
    text = offer_text("\n".join([lines[0], *body, *chosen.values()]))
    return text, "\n".join(kept).strip()


# Capital letter after the colon of a «Label: value» line (guide: «Nach Doppelpunkt schreiben wir immer in Grossbuchstaben weiter»).
def capitalised_line(line: str) -> str:
    match = _LABEL_LINE.match(line)
    if match is None or not match.group(2):
        return line
    return f"{match.group(1)}: {_capitalise(match.group(2))}"


# The colours of the colour line as the guide writes them: up to six from light to dark, more only as their number.
def colours_value(value: str) -> str:
    more = _MORE_COLOURS.search(value)
    listed = value[: more.start()] if more else value
    names = list(dict.fromkeys(_capitalise(name.strip()) for name in listed.split(",") if name.strip()))
    if more and not more.group(1):
        return f"über {len(names)} Farben"
    count = len(names) + (int(more.group(1)) if more else 0)
    if count > MAX_COLOURS_WRITTEN:
        return f"{count} Farben"
    return ", ".join(sorted(names, key=lambda name: (_colour_rank(name), names.index(name))))


# Sizes in cm with two decimals and a decimal comma («Grösse: 18,00 x 0,70 cm», «Grösse: Ø 7,00 x 22,00 cm»); a volume in the size
# becomes its own «Inhalt:» line in ml or l.
def size_lines(value: str) -> list[str]:
    lines = []
    if volume := _VOLUME.search(value):
        lines.append(f"{CONTENT_LABEL}: {_volume(volume.group(1), volume.group(2))}")
        value = (value[: volume.start()] + value[volume.end() :]).strip(" ,;/")
    value = re.sub(r"(?i)durchmesser\s*", "Ø ", value).strip()
    if textile := _TEXTILE_SIZE_RANGE.match(value):
        return [f"{TEXTILE_SIZE_LABEL}: {textile.group(1).upper()} – {textile.group(2).upper()}", *lines]
    if re.search(r"\bmm\b", value) and not re.search(r"\bcm\b", value):
        value = _NUMBER.sub(lambda number: _decimals(_float(number.group(1)) / 10), value).replace("mm", "cm")
    elif re.search(r"\bcm\b", value):
        value = _NUMBER.sub(lambda number: _decimals(_float(number.group(1))), value)
    return ([f"{SIZE_LABEL}: {value}"] if value else []) + lines


# Following positions of the same article (same article number, directly below each other) print only what differs from the first
# position, after «Ausführung wie oben, jedoch:»; one that differs only in quantity prints no text (Staffel, guide: «stellt
# verschiedene Mengen ohne Textwiederholung dar»). The positions themselves keep their full text.
def printed_lines(lines: list[QuoteLine]) -> list[QuoteLine]:
    printed = []
    main: QuoteLine | None = None
    previous: QuoteLine | None = None
    for line in lines:
        if main is not None and previous is not None and _same_article(main, line):
            # Another quantity of the version just above prints no text, also below a variant.
            differing = [] if _version(previous) == _version(line) else _differing_lines(main, line)
            text = "\n".join([VARIANT_INTRO, *differing]) if differing else ""
            printed.append(line.model_copy(update={"description": text, "details": ""}))
            previous = line
            continue
        main = line if line.product_reference and line.type == QuoteLineType.PRODUCT else None
        previous = main
        printed.append(line.model_copy(update={"description": without_title_gap(line.description)}))
    return printed


# The positions of one article directly below each other (guide: following positions «nicht durch andere Artikel trennen»): the
# article where it first appears, each version (text, colour) with its quantities ascending, the versions in the order given.
def grouped_versions(lines: list[QuoteLine]) -> list[QuoteLine]:
    order, _ = tier_order(lines)
    return [lines[index] for index in order]


# The same order as indexes, and the indexes of the lines that repeat a version of an article with a quantity it already has (Tim,
# 23.12.2026: «es darf keine doppelten mengen bzw exakt identische positionen geben»), the first of them is kept.
def tier_order(lines: list[QuoteLine]) -> tuple[list[int], list[int]]:
    articles: dict[tuple[str, str], dict[tuple[str, ...], list[int]]] = {}
    order: list[tuple[str, str] | int] = []
    for index, line in enumerate(lines):
        if line.type != QuoteLineType.PRODUCT or not line.product_reference:
            order.append(index)
            continue
        article = (_key(line.product_reference), _key(_title(line.description)))
        if article not in articles:
            articles[article] = {}
            order.append(article)
        articles[article].setdefault(_version(line), []).append(index)
    grouped: list[int] = []
    repeated: list[int] = []
    for item in order:
        if isinstance(item, int):
            grouped.append(item)
            continue
        for version in articles[item].values():
            ordered = sorted(version, key=lambda index: lines[index].quantity)
            grouped.extend(ordered)
            seen: set[float] = set()
            for index in ordered:
                if lines[index].quantity in seen:
                    repeated.append(index)
                seen.add(lines[index].quantity)
    return grouped, repeated


# The quantities of one version of an article (same article, title, colour and text) as indexes, quantities ascending; only versions
# with more than one quantity.
def tier_groups(lines: list[QuoteLine]) -> list[list[int]]:
    versions: dict[tuple[str, ...], list[int]] = {}
    for index, line in enumerate(lines):
        if line.type == QuoteLineType.PRODUCT and line.product_reference:
            key = (_key(line.product_reference), _key(_title(line.description)), *_version(line))
            versions.setdefault(key, []).append(index)
    return [sorted(version, key=lambda index: lines[index].quantity) for version in versions.values() if len(version) > 1]


# The quote as it is printed (PDF, translation): its lines with the texts of printed_lines.
def printed_quote(quote: Quote | None) -> Quote | None:
    if quote is None:
        return None
    return quote.model_copy(update={"lines": printed_lines(quote.lines)})


# For each line the index of the line whose full text it refers to («wie oben»), None for a line with its own text.
def variant_of(lines: list[QuoteLine]) -> list[int | None]:
    result: list[int | None] = []
    main_index: int | None = None
    for index, line in enumerate(lines):
        if main_index is not None and _same_article(lines[main_index], line):
            result.append(main_index)
            continue
        main_index = index if line.product_reference and line.type == QuoteLineType.PRODUCT else None
        result.append(None)
    return result


def _same_article(main: QuoteLine, line: QuoteLine) -> bool:
    if line.type != QuoteLineType.PRODUCT or not line.product_reference:
        return False
    if line.product_reference.strip().casefold() != (main.product_reference or "").strip().casefold():
        return False
    return _title(line.description) == _title(main.description)


def _differing_lines(main: QuoteLine, line: QuoteLine) -> list[str]:
    known = {_key(text) for text in _text_lines(main)}
    return [text for text in _text_lines(line) if _key(text) not in known]


# The lines of a position's text after the title (attributes, finishing, notes), without blank lines.
def _text_lines(line: QuoteLine) -> list[str]:
    description = line.description.splitlines()
    return [text.strip() for text in [*description[1:], *line.details.splitlines()] if text.strip()]


def _version(line: QuoteLine) -> tuple[str, ...]:
    return (_key(line.colour), *(_key(text) for text in _text_lines(line)))


def _title(text: str) -> str:
    return next((line.strip() for line in text.splitlines() if line.strip()), "")


def _key(text: str) -> str:
    return " ".join(text.split()).casefold()


def _format_line(line: str) -> list[str]:
    if not line:
        return []
    match = _LABEL_LINE.match(line)
    if match is None:
        return [line]
    label = _LABELS.get(match.group(1).strip().casefold(), match.group(1).strip())
    value = match.group(2).strip()
    if not value:
        return [] if label in _DROPPED_WHEN_EMPTY else [line]
    if label == COLOURS_LABEL:
        value = colours_value(value)
    elif label == MATERIAL_LABEL:
        value = re.sub(r",(?=\S)", ", ", value)
    elif label in (SIZE_LABEL, CONTENT_LABEL):
        return [capitalised_line(text) for text in size_lines(value)] if label == SIZE_LABEL else [f"{label}: {_content(value)}"]
    elif label == PACKAGING_LABEL:
        value = re.sub(r"(?i)^in\s+", "", value)
        value = _PACKAGING_WORDS.get(value.casefold(), value)
    elif label == DETAILS_LABEL:
        value = _origin(value)
    elif label == TEXTILE_SIZE_LABEL and (textile := _TEXTILE_SIZE_RANGE.match(value)):
        value = f"{textile.group(1).upper()} – {textile.group(2).upper()}"
    return [capitalised_line(f"{label}: {value}")]


# A writing instrument without a «Details:» line gets it from its refill colour when there is only one (Tim, 10.12.2026, as the ERP
# writes it: «Minenfarbe: Blauschreibend» becomes «Details: Mine blauschreibend»). Several colours stay as they are.
def _details_from_refill(body: list[str]) -> list[str]:
    labels = [match.group(1).strip() if (match := _LABEL_LINE.match(line)) else "" for line in body]
    refills = [index for index, label in enumerate(labels) if label.casefold() == REFILL_LABEL.casefold()]
    if DETAILS_LABEL in labels or len(refills) != 1:
        return body
    value = body[refills[0]].split(":", 1)[1].strip()
    if not value or _SEVERAL.search(value):
        return body
    details = f"{DETAILS_LABEL}: {REFILL_WORD} {value[0].lower()}{value[1:]}"
    return [details if index == refills[0] else line for index, line in enumerate(body)]


_SIDES_PART = re.compile(r"^(\d+-seitig|auf\s.+)$", re.IGNORECASE)
_SIDES_WITH_AREA = re.compile(r"^\d+-seitig \(([^)]*)\)$", re.IGNORECASE)
# The commas between the parts of a finishing line, not the ones in «ca. 1,6 cm» or inside a name in guillemets.
_PART_SEPARATOR = re.compile(r",(?!\d)(?![^«]*»)\s*")
_PLACE_PREPOSITION = re.compile(r"^auf\s+", re.IGNORECASE)
# Places that stand without «auf»: «rundum», «unten rechts», «neben dem Clip».
_ADVERB_PLACES = {
    "aussen", "durch", "gegenüber", "grossflächig", "hinten", "in", "innen", "links", "mittig", "neben", "oben", "rechts", "rundum", "seitlich",
    "über", "unten", "unter", "vollflächig", "vor", "vorne", "zwischen",
}  # fmt: skip
# The words of a print position that are no nouns; the shop's export writes all of them small («auf_linke_brust»).
_SMALL_PLACE_WORDS = _ADVERB_PLACES | {
    "abgeflachten", "am", "auf", "beide", "breit", "cm", "das", "dem", "den", "der", "die", "farbig", "für", "gelben", "gross", "grosses", "grünen", "hochkant",
    "im", "klein", "kleinen", "kleines", "lang", "lange", "längs", "linke", "linkem", "linken", "linker", "links/rechts", "mit", "mm", "nur", "obere",
    "oberen", "oder", "ohne", "orangen", "quer", "rechte", "rechtem", "rechten", "rechter", "rote", "roten", "und", "untere", "vom", "weisse", "x", "zweite",
}  # fmt: skip
_WRITTEN_UMLAUTS = ((re.compile(r"ae"), "ä"), (re.compile(r"oe"), "ö"), (re.compile(r"(?<![aeäq])ue"), "ü"))
# No place but a service the export lists among the print positions.
_NO_PLACE_PREFIX = "zusatzservice"


# A print position as the quote writes it: «rueckseite_mittig» «Rückseite mittig», «auf_linke_brust» «linke Brust».
def _place_text(place: str) -> str:
    written = " ".join(_PLACE_PREPOSITION.sub("", place.replace("_", " ").strip()).split())
    if place[1:] != place[1:].lower():
        # Written out already («Auf Schaft», «Vorderseite (Rad rechts)»).
        first, _, rest = written.partition(" ")
        return f"{first.lower() if first.casefold() in _SMALL_PLACE_WORDS else first} {rest}".strip()
    words = []
    for word in written.lower().split():
        for pattern, umlaut in _WRITTEN_UMLAUTS:
            word = pattern.sub(umlaut, word)
        words.append(word if word in _SMALL_PLACE_WORDS else word[:1].upper() + word[1:])
    return " ".join(words)


# «Tampondruck, auf Clip, 1-farbig, «Muster AG»-Logo» -> its four parts.
def finishing_parts(text: str) -> list[str]:
    return [part.strip() for part in _PART_SEPARATOR.split(text) if part.strip()]


def is_adverb_place(text: str) -> bool:
    return text.split(" ", 1)[0].casefold() in _ADVERB_PLACES


# «auf Vorderseite und Rückseite», «rundum», «unten rechts».
def _places_text(positions: list[str]) -> str:
    places = list(
        dict.fromkeys(
            _place_text(position)
            for position in positions
            if position.strip() and not position.strip().casefold().startswith(_NO_PLACE_PREFIX)
        )
    )
    nouns = [place for place in places if not is_adverb_place(place)]
    return " und ".join([*([f"auf {' und '.join(nouns)}"] if nouns else []), *(place for place in places if is_adverb_place(place))])


# The finishing line says where the print goes, as the guide writes it (Tim, 14.12.2026: «Technik, Position, Anzahl Farben, «Logo»-Logo»,
# e.g. «Gravur, auf Schaft, «bb»-Logo»): the technique, «, auf» and the print positions the pricing chose, then colours and logo.
# «1-seitig» and a position the model wrote give way to them. Without exactly one finishing line or without positions the details stay as they are.
def finishing_with_positions(details: str, positions: list[str]) -> str:
    places = _places_text(positions)
    lines = details.splitlines()
    found = [index for index, line in enumerate(lines) if line.strip().startswith(f"{FINISHING_LABEL}:")]
    if not places or len(found) != 1:
        return details
    parts = finishing_parts(lines[found[0]].split(":", 1)[1])
    if not parts:
        return details
    technique = re.split(r"\s+auf\s+", parts[0], maxsplit=1, flags=re.IGNORECASE)[0].strip()
    if not technique:
        return details
    rest = [
        area.group(1) if (area := _SIDES_WITH_AREA.match(part)) else part
        for index, part in enumerate(parts[1:])
        if part and not _SIDES_PART.match(part) and part.casefold() != places.casefold() and not (index == 0 and is_adverb_place(part))
    ]
    line = f"{FINISHING_LABEL}: {technique}, {places}" + "".join(f", {part}" for part in rest)
    return "\n".join(line if index == found[0] else text for index, text in enumerate(lines))


def _rank(line: str) -> int:
    label = line.split(":", 1)[0]
    if label in _ORDER_BEFORE:
        return _ORDER_BEFORE.index(label)
    if label in _ORDER_AFTER:
        return len(_ORDER_BEFORE) + 1 + _ORDER_AFTER.index(label)
    return len(_ORDER_BEFORE)


def _colour_rank(name: str) -> tuple[int, int]:
    main = re.split(r"[/|]", name.casefold())[0]
    best = (len(_COLOUR_FAMILIES), -1)
    for family, words in enumerate(_COLOUR_FAMILIES):
        position = max(main.rfind(word) for word in words)
        if position > best[1]:
            best = (family, position)
    shade = -1 if any(word in main for word in _LIGHT_WORDS) else 1 if any(word in main for word in _DARK_WORDS) else 0
    return (best[0], shade)


# The origin as the article text names it, «Made in Europe» or «Made in Switzerland»; "" for other countries (guide: the origin only
# where it adds value, e.g. «Made in Europe»).
def origin_detail(country: str) -> str:
    country = country.strip()
    if country in _SWISS:
        return MADE_IN_SWITZERLAND
    if country in _EU_COUNTRIES:
        return MADE_IN_EUROPE
    return ""


# «Hergestellt in Deutschland» (texts made before 08.12.2026) becomes «Made in Europe».
def _origin(value: str) -> str:
    match = re.match(r"(?i)^hergestellt in (.+)$", value.strip())
    if match is None:
        return value
    return origin_detail(match.group(1)) or value


def _content(value: str) -> str:
    volume = _VOLUME.search(value)
    return _volume(volume.group(1), volume.group(2)) if volume else value


# «35 cl» becomes «350 ml», «0.5 Liter» «0,5 l» (guide: «Inhalt: 0,3 l» or «Inhalt: 300 ml», not cl or dl).
def _volume(number: str, unit: str) -> str:
    value = _float(number)
    unit = unit.casefold()
    if unit in ("cl", "dl"):
        value, unit = value * (10 if unit == "cl" else 100), "ml"
    elif unit == "liter":
        unit = "l"
    text = f"{value:.3f}".rstrip("0").rstrip(".").replace(".", ",")
    return f"{text} {unit}"


def _decimals(value: float) -> str:
    return f"{value:.{SIZE_DECIMALS}f}".replace(".", ",")


def _float(text: str) -> float:
    return float(text.replace(",", "."))


def _capitalise(text: str) -> str:
    return text[:1].upper() + text[1:]
