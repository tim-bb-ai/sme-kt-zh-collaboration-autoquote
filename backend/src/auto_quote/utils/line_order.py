from dataclasses import dataclass, field

from auto_quote.models.quote import QuoteLine, QuoteLineType
from auto_quote.utils.offer_text import FINISHING_LABEL


@dataclass
class _Block:
    articles: list[int] = field(default_factory=list)
    costs: list[int] = field(default_factory=list)


def _starts_with(line: QuoteLine, prefixes: list[str]) -> bool:
    reference = line.product_reference or ""
    return any(prefix and reference.startswith(prefix) for prefix in prefixes)


# Order of the quote lines as the ERP prints them (Tim, 10.12.2026). The cost line of an article (e.g. «print costs included»)
# stands directly below the articles it belongs to. When all articles have the same cost lines, one set of them follows the
# last article; when they differ or cost something, each block of articles is followed by its own cost lines and a separator (None here). All
# other closing lines (sample, postage ...) come last in the order of their prefixes. Lines without a matching prefix are
# articles and keep their order. Returns indexes into lines; None marks a separator.
def arrange_lines(
    lines: list[QuoteLine], closing_prefixes: list[str], cost_prefixes: list[str], other_words: list[str] | None = None
) -> list[int | None]:
    blocks: list[_Block] = []
    tail: list[int] = []
    others: set[int] = set()
    for index, line in enumerate(lines):
        if line.type == QuoteLineType.TEXT:
            continue
        if _is_other_cost(line, other_words or []):
            others.add(index)
            tail.append(index)
        elif _starts_with(line, cost_prefixes):
            if not blocks:
                blocks.append(_Block())
            blocks[-1].costs.append(index)
        elif _starts_with(line, closing_prefixes):
            tail.append(index)
        else:
            if not blocks or blocks[-1].costs:
                blocks.append(_Block())
            blocks[-1].articles.append(index)

    # Guide order: articles, sample, ancillary costs, other costs, postage; other costs go before the last closing prefix.
    def rank(index: int) -> float:
        if index in others:
            return len(closing_prefixes) - 1.5
        reference = lines[index].product_reference or ""
        return next((number for number, prefix in enumerate(closing_prefixes) if prefix and reference.startswith(prefix)), 0)

    tail.sort(key=rank)

    def signature(block: _Block) -> tuple:
        return tuple(
            (lines[index].product_reference, lines[index].description.strip(), lines[index].unit_price, lines[index].total)
            for index in block.costs
        )

    # Price-free cost lines that are all the same, with every priced article finished, go once below the last article wherever
    # the model put them. Otherwise the place decides: a cost line belongs to the articles above it. A block without cost lines
    # can only be the last one (a block ends with its cost lines). Charged costs are never merged: the same amount twice is two.
    costs = [index for block in blocks for index in block.costs]
    charged = any(lines[index].total for index in costs)
    kinds = {(lines[index].product_reference, lines[index].description.strip()) for index in costs}
    articles = [index for block in blocks for index in block.articles]
    priced = [lines[index] for index in articles if lines[index].product_reference and lines[index].unit_price]
    shared = not charged and len(kinds) <= 1 and all(_is_finished(line) for line in priced)
    differ = not shared and len(blocks) > 1 and (charged or len({signature(block) for block in blocks}) > 1)
    arranged: list[int | None] = []
    if differ:
        for block in blocks:
            arranged += [*block.articles, *_once(lines, block.costs), None]
    else:
        arranged += articles
        arranged += _once(lines, costs)
    return arranged + tail


def _is_other_cost(line: QuoteLine, words: list[str]) -> bool:
    if line.product_reference or not words:
        return False
    title = line.description.strip().splitlines()[0].casefold() if line.description.strip() else ""
    return any(word.casefold() in title for word in words if word)


def _is_finished(line: QuoteLine) -> bool:
    return bool(line.finishing.strip()) or f"{FINISHING_LABEL}:" in f"{line.description}\n{line.details}"


# Price-free cost lines that are the same appear once.
def _once(lines: list[QuoteLine], indexes: list[int]) -> list[int]:
    seen: set[tuple] = set()
    kept = []
    for index in indexes:
        line = lines[index]
        key = (line.product_reference, line.description.strip())
        if line.total == 0 and key in seen:
            continue
        seen.add(key)
        kept.append(index)
    return kept


# The arranged lines; a separator becomes a text line with the given text, or is left out without one. Cost lines that are the
# same for all articles appear once.
def arranged_lines(
    lines: list[QuoteLine], closing_prefixes: list[str], cost_prefixes: list[str], separator: str = "", other_words: list[str] | None = None
) -> list[QuoteLine]:
    result = []
    for index in arrange_lines(lines, closing_prefixes, cost_prefixes, other_words):
        if index is not None:
            result.append(lines[index])
        elif separator:
            result.append(separator_line(separator))
    return result


def separator_line(text: str) -> QuoteLine:
    return QuoteLine(type=QuoteLineType.TEXT, product_reference=None, description=text, quantity=0, unit="", unit_price=0, total=0)
