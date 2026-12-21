import re


# The title of a quote names its articles, «A & B» or «A, B & C», without model names (bb's quote guide). The model writes the first
# title; when the salesperson adds, removes or replaces an article, the title follows (Tim, 21.12.2026).
_SEPARATOR = re.compile(r"\s*,\s+|\s+&\s+")
# What comes after one of these describes the article («Tasche aus Baumwolle», «Trinkflasche 500 ml»).
_DESCRIPTION = re.compile(
    r"\s+(?:aus|mit|für|fürs|im|in|ohne|von|zu|zum|zur|und|inkl\.?|bevorzugt|\d+(?:[.,]\d+)?\s*(?:ml|cl|l|mm|cm|g|kg))(?=\s|$).*$|[,(;:].*$",
    re.IGNORECASE,
)
_UMLAUTS = str.maketrans({"ä": "a", "ö": "o", "ü": "u", "ß": "s"})
_PLURAL = re.compile(r"(?:en|er|e|n|s)$")
MIN_WORD_CHARS = 5


# The name an article has in the title: brand and kind. kinds are words known to be the kind of an article (lower case), so that a model
# name after it goes («Marke Kugelschreiber X20» becomes «Marke Kugelschreiber»).
def title_name(article: str, kinds: set[str] | None = None) -> str:
    article = article.strip()
    words = (_DESCRIPTION.sub("", article).strip() or article).split()
    for index in range(len(words) - 1, -1, -1):
        if words[index].lower() in (kinds or set()):
            return " ".join(words[: index + 1])
    # A model code or a size at the end («Notizbuch A5»).
    while len(words) > 1 and re.search(r"\d", words[-1]):
        words.pop()
    return " ".join(words)


# Whether two names mean the same kind of article: singular or plural, with or without its brand («Einkaufstaschen», «Einkaufstasche»).
def same_kind(first: str, second: str, kinds: set[str] | None = None) -> bool:
    one, other = _kind(first, kinds), _kind(second, kinds)
    if not one or not other:
        return False
    short, long = sorted((one, other), key=len)
    return one == other or (len(short) >= MIN_WORD_CHARS and long.endswith(short))


# The title after a change of the articles. always follows a title the model wrote; one written by hand only follows when it names one of
# the articles («Weihnachtsaktion 2026» stays).
def followed_title(title: str, before: list[str], after: list[str], always: bool, kinds: set[str] | None = None) -> str:
    def named(name: str, names: list[str]) -> bool:
        return any(same_kind(name, other, kinds) for other in names)

    parts = [part for part in _SEPARATOR.split(title.strip()) if part]
    if parts and not always and not any(named(part, before) for part in parts):
        return title
    added = [name for name in after if not named(name, before)]
    removed = [name for name in before if not named(name, after)]
    if not added and not removed:
        return title
    new: list[str] = []
    for name in added:
        short = title_name(name, kinds)
        if not named(short, [*parts, *new]):
            new.append(short)
    kept: list[str] = []
    for part in parts:
        if named(part, removed) and not named(part, after):
            # Another article in its place takes its place in the title too.
            if new and len(removed) == len(added):
                kept.append(new.pop(0))
            continue
        kept.append(part)
    kept += new
    if not kept:
        return title
    return f"{', '.join(kept[:-1])} & {kept[-1]}" if len(kept) > 1 else kept[0]


def _kind(name: str, kinds: set[str] | None) -> str:
    words = re.findall(r"[^\W\d_]+", title_name(name, kinds).lower().translate(_UMLAUTS))
    return _PLURAL.sub("", words[-1]) if words else ""
