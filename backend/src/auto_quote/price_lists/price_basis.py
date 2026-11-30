import re

from auto_quote.price_lists.models import PriceBasis, PriceBasisSource, PriceKind


# Hints are looked for in the file name first: it always wins (e.g. "PL_Taschenmesser_CHF_2026_brutto -34%_0925.xlsx").
# Only what the file name leaves open is looked for in the document, in its first lines where price lists state their prices.
DOCUMENT_HEAD_LENGTH = 3000

_DISCOUNT_IN_FILE_NAME = re.compile(r"(?:brutto|listenpreis|listpreis|lp)?\s*[-−–]\s*(\d+(?:[.,]\d+)?)\s*%", re.IGNORECASE)
_DISCOUNT_IN_DOCUMENT = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*%\s*(?:lieferanten|händler|wiederverkäufer)?(?:rabatt|discount)"
    r"|(?:lieferanten|händler|wiederverkäufer)?(?:rabatt|discount)\s*(?:von|:)?\s*(\d+(?:[.,]\d+)?)\s*%",
    re.IGNORECASE,
)
_NET = re.compile(r"\bnetto(?:preis(?:e)?)?\b|\bnet\s*price|\beinkaufspreis(?:e)?\b|\bEK\b", re.IGNORECASE)
# No word boundary after the words: file names glue them to the next one, e.g. "ListenpreisCHF".
_GROSS = re.compile(r"\bbrutto(?:preis(?:e)?)?|\blisten?preis(?:e)?|\blist\s*price|\bLP\b|\bUVP\b|\bRRP\b", re.IGNORECASE)
_CURRENCY = re.compile(r"\b(CHF|EUR|USD|GBP)\b")


def detect_price_basis(file_name: str, document_text: str) -> PriceBasis | None:
    name = file_name.replace("_", " ")
    head = document_text[:DOCUMENT_HEAD_LENGTH]

    if match := _DISCOUNT_IN_FILE_NAME.search(name):
        return _gross(match.group(1), PriceBasisSource.FILE_NAME, match.group(0).strip())
    if match := _NET.search(name):
        return PriceBasis(kind=PriceKind.NET, source=PriceBasisSource.FILE_NAME, hint=match.group(0))
    if match := _GROSS.search(name):
        # The file name says list prices but not the discount: the discount may still be in the document.
        if discount := _DISCOUNT_IN_DOCUMENT.search(document_text):
            return _gross(
                discount.group(1) or discount.group(2), PriceBasisSource.DOCUMENT, f"{match.group(0)} (Dateiname), {discount.group(0)}"
            )
        return PriceBasis(kind=PriceKind.GROSS, source=PriceBasisSource.FILE_NAME, hint=match.group(0))

    if discount := _DISCOUNT_IN_DOCUMENT.search(document_text):
        return _gross(discount.group(1) or discount.group(2), PriceBasisSource.DOCUMENT, discount.group(0))
    gross = _GROSS.search(head)
    net = _NET.search(head)
    if net and not gross:
        return PriceBasis(kind=PriceKind.NET, source=PriceBasisSource.DOCUMENT, hint=net.group(0))
    if gross:
        return PriceBasis(kind=PriceKind.GROSS, source=PriceBasisSource.DOCUMENT, hint=gross.group(0))
    return None


def detect_currency(file_name: str, document_text: str) -> str | None:
    match = _CURRENCY.search(file_name.replace("_", " ")) or _CURRENCY.search(document_text[:DOCUMENT_HEAD_LENGTH])
    return match.group(1) if match else None


def _gross(discount: str, source: PriceBasisSource, hint: str) -> PriceBasis:
    return PriceBasis(kind=PriceKind.GROSS, discount_percent=float(discount.replace(",", ".")), source=source, hint=hint)
