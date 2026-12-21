from dataclasses import dataclass
from math import floor


# One line of a quote or position of a draft, as far as its quantity tier is concerned.
@dataclass(frozen=True)
class OrderedColour:
    # What has to be the same for the quantities to count together (article and finishing); None for a line that never counts together.
    article: tuple[str, str, int] | None
    colour: str
    quantity: float
    # What the finishing of this colour is (see finishing_key): colours finished alike share the setup, another print colour needs its own.
    finishing: str = ""


# The quantities that count for a line of an article ordered in several colours; both 0 where the line's own quantity counts.
@dataclass(frozen=True)
class OrderQuantities:
    # The total of all colours: its price tier counts.
    tier: float = 0
    # The total of the colours finished alike: they share one setup.
    setup: float = 0


# An article ordered in several colours with the same finishing counts with its total. A colour that stands there twice is a comparison
# of quantities, not one order: nothing is added up.
def order_quantities(lines: list[OrderedColour]) -> list[OrderQuantities]:
    groups: dict[tuple[str, str, int], list[OrderedColour]] = {}
    for line in lines:
        if line.article is not None:
            groups.setdefault(line.article, []).append(line)
    quantities = []
    for line in lines:
        group = groups.get(line.article, []) if line.article is not None else []
        if len(group) < 2 or len({other.colour.strip().casefold() for other in group}) < len(group):
            quantities.append(OrderQuantities())
            continue
        alike = [other for other in group if other.finishing == line.finishing]
        quantities.append(OrderQuantities(tier=sum(other.quantity for other in group), setup=sum(other.quantity for other in alike)))
    return quantities


# The quantities raised in proportion, in whole pieces, so that together they reach the minimum (30 and 30 for 100 pieces: 50 and 50).
def raised_to_minimum(quantities: list[float], minimum: float) -> list[float]:
    total = sum(quantities)
    if total <= 0 or total >= minimum:
        return quantities
    exact = [quantity * minimum / total for quantity in quantities]
    raised = [float(floor(value)) for value in exact]
    by_remainder = sorted(range(len(exact)), key=lambda index: raised[index] - exact[index])
    for index in by_remainder[: round(minimum - sum(raised))]:
        raised[index] += 1
    return raised
