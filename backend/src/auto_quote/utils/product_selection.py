import difflib
import math
import re
from collections import Counter
from collections.abc import Callable
from functools import lru_cache

from auto_quote.models.product import Product


# With whole supplier price lists and the online shop in the catalogue, it is too large to send to the model with every quote. These
# products are narrowed down to those that share words with the request (product name, article number, colour, ...); products entered
# by hand (services, flat costs, articles agreed in the ERP) always go along.
MAX_PRICE_LIST_PRODUCTS = 30
MIN_WORD_LENGTH = 3
# A word in the Modell spec (e.g. "Climber") says more than one anywhere in the product.
MODEL_WORD_WEIGHT = 3
COVERED_WORD_DECAY = 0.5
# Endings stripped before comparing, so "Isolierflaschen" finds "Isolierflasche" and "faltbare" finds "faltbar".
_ENDINGS = ("en", "em", "er", "es", "e", "n", "s")
MIN_STEM_LENGTH = 5
# Spec values that are prices, quantities or file names: a quantity in the request ("200 Stück") must not match a price tier.
_IGNORED_SPEC_KEYS = {"Staffelpreise Artikel", "Mindestmenge", "Quelle", "Preis", "Staffelpreise"}
# A request word the catalogue does not know is compared with the catalogue's words, so a typo ("Leutturm") still finds the product
# ("Leuchtturm"). Only longer words, and only close matches: short words and names would match the wrong products.
MIN_FUZZY_LENGTH = 6
FUZZY_CUTOFF = 0.85

_WORD = re.compile(r"\d+(?:[.,]\d+)+|[\w.]+", re.UNICODE)
# A brand written together with a number ("Leuchtturm1917") also counts as the brand alone.
_NAME_WITH_NUMBER = re.compile(r"([^\W\d_]{3,})\d+")
# What tells one article from the next of its kind: volume, capacity, power, grammage and paper format («22 Liter», «0,5 l», «10'000 mAh»,
# «160 g/m²», «A5»). A capital L after a number is a size of a textile, no volume.
_MEASURE = re.compile(
    r"(?<![\w.,'’])(\d{1,3}(?:['’]\d{3})+|\d+(?:[.,]\d+)?)\s?(ml|cl|dl|l|[Ll]itern?|[Ll]tr|m[Aa][Hh]|GB|g/m[²2]|[Zz]oll|W|[Ww]att)(?!\w)"
)
_PAPER_FORMAT = re.compile(r"\b[Aa][3-7]\b")
_MILLILITRES = {"ml": 1, "cl": 10, "dl": 100, "l": 1000, "liter": 1000, "litern": 1000, "ltr": 1000}
_MEASURE_UNITS = {"mah": "mah", "gb": "gb", "g/m²": "g/m²", "g/m2": "g/m²", "zoll": "zoll", "w": "watt", "watt": "watt"}
# «Rucksäcke» and «Notizbücher» are found under «Rucksack» and «Notizbuch».
_UMLAUTS = str.maketrans("äöü", "aou")
# Words every product shares, and the words of a greeting or of the prompt around the request; they say nothing about the product.
_COMMON_WORDS = {
    *("und", "mit", "der", "die", "das", "für", "von", "pro", "stk", "aus", "auf", "the", "and", "with", "for"),
    *("guten", "tag", "freundliche", "grüsse", "gruss", "liebe", "lieber", "hallo", "bitte", "danke", "gerne", "hätten", "wir"),
    *("unser", "unserem", "unseren", "unsere", "offerte", "anfrage", "sowie", "extracted", "details", "none"),
    *("ich", "bin", "ein", "eine", "einem", "einen", "einer", "möchte", "möchten", "stück", "firma"),
}


def select_products(products: list[Product], request: str, is_price_list_product: Callable[[Product], bool]) -> list[Product]:
    always = [product for product in products if not is_price_list_product(product)]
    candidates = [
        (product, _product_words(_product_text(product)), _product_words(product.spec.get("Modell", "")))
        for product in products
        if is_price_list_product(product)
    ]
    request_words = _with_close_matches(_words(request), set().union(*(product_words for _, product_words, _ in candidates)))
    # Rare words (a product name) weigh more than words many products share (a material, a colour).
    document_frequency = Counter(word for _, product_words, _ in candidates for word in product_words & request_words)
    weight = {word: math.log((len(candidates) + 1) / (count + 1)) + 1 for word, count in document_frequency.items()}
    matching = [
        (product, request_words & product_words, request_words & model_words)
        for product, product_words, model_words in sorted(candidates, key=lambda candidate: candidate[0].product_reference)
        if request_words & product_words
    ]
    # Picked one at a time; every pick halves the weight of the words it matched, so a request for two articles brings both, not
    # thirty variants of the first.
    chosen: list[Product] = []
    while matching and len(chosen) < MAX_PRICE_LIST_PRODUCTS:
        best = max(
            range(len(matching)),
            key=lambda index: (
                sum(weight[word] for word in matching[index][1])
                + MODEL_WORD_WEIGHT * sum(weight.get(word, 1) for word in matching[index][2]),
                -index,
            ),
        )
        product, matches, _ = matching.pop(best)
        chosen.append(product)
        for word in matches:
            weight[word] *= COVERED_WORD_DECAY
    return always + chosen


# Words of a text as the product selection compares them (lower case, stemmed, without greetings and quantities).
def text_words(text: str) -> set[str]:
    return _words(text)


def with_close_matches(words: set[str], vocabulary: set[str]) -> set[str]:
    return _with_close_matches(words, vocabulary)


# The words of the whole catalogue take seconds, and its texts change only with an import.
@lru_cache(maxsize=20_000)
def _product_words(text: str) -> frozenset[str]:
    return frozenset(_words(text))


def _product_text(product: Product) -> str:
    spec_values = [value for key, value in product.spec.items() if key not in _IGNORED_SPEC_KEYS]
    return " ".join([product.product_reference, product.description, *spec_values])


def _words(text: str) -> set[str]:
    words = {word.strip(".").casefold() for word in _WORD.findall(text)}
    words |= {match.group(1) for word in words if (match := _NAME_WITH_NUMBER.fullmatch(word))}
    kept = [word for word in words if len(word) >= MIN_WORD_LENGTH and word not in _COMMON_WORDS and not _is_quantity(word)]
    return {_stem(word.translate(_UMLAUTS)) for word in kept} | _measures(text)


# The measures of a text in one unit each, so «0,5 l» finds «500 ml».
def _measures(text: str) -> set[str]:
    measures = {match.casefold() for match in _PAPER_FORMAT.findall(text)}
    for number, unit in _MEASURE.findall(text):
        value, unit = float(re.sub("['’]", "", number).replace(",", ".")), unit.casefold()
        measures.add(f"{value * _MILLILITRES[unit]:g} ml" if unit in _MILLILITRES else f"{value:g} {_MEASURE_UNITS[unit]}")
    return measures


def _with_close_matches(words: set[str], vocabulary: set[str]) -> set[str]:
    close = set()
    for word in words:
        if word in vocabulary or len(word) < MIN_FUZZY_LENGTH or not word[0].isalpha():
            continue
        similar = [known for known in vocabulary if known[:1] == word[:1] and abs(len(known) - len(word)) <= 2]
        close.update(difflib.get_close_matches(word, similar, n=1, cutoff=FUZZY_CUTOFF))
    return words | close


# Plain numbers up to four digits are quantities or sizes ("200", "2500"); article numbers have separators or more digits.
def _is_quantity(word: str) -> bool:
    return word.isdigit() and len(word) <= 4


def _stem(word: str) -> str:
    for ending in _ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= MIN_STEM_LENGTH:
            return word[: -len(ending)]
    return word
