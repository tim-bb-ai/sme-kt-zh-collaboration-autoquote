from dataclasses import dataclass


# One line of a quote or position of a draft, as far as its quantity tier is concerned.
@dataclass(frozen=True)
class OrderedColour:
    # What has to be the same for the quantities to count together (article and finishing); None for a line that never counts together.
    article: tuple[str, str, int] | None
    colour: str
    quantity: float


# The quantity whose price tier counts for each line: the total of an article ordered in several colours with the same finishing, else 0
# (the line's own quantity counts). A colour that stands there twice is a comparison of quantities, not one order: nothing is added up.
def order_quantities(lines: list[OrderedColour]) -> list[float]:
    groups: dict[tuple[str, str, int], list[OrderedColour]] = {}
    for line in lines:
        if line.article is not None:
            groups.setdefault(line.article, []).append(line)
    totals = {
        article: sum(line.quantity for line in group)
        for article, group in groups.items()
        if len(group) > 1 and len({line.colour.strip().casefold() for line in group}) == len(group)
    }
    return [totals.get(line.article, 0) if line.article is not None else 0 for line in lines]
