import re
from collections.abc import Iterable

from auto_quote.utils.offer_text import FINISHING_LABEL, finishing_parts, finishing_with_positions, is_adverb_place


_COLOURS = re.compile(r"^(\d+)-farbig\s*(.*)$", re.IGNORECASE)
_PLACE = re.compile(r"^(\d+-seitig\b.*|rundum\b.*|auf\s.+)$", re.IGNORECASE)
_LOGO = re.compile(r"»-Logo\b")
_WORD = re.compile(r"\w+")
_FILLER = {"in", "der", "die", "mit"}


def is_finishing_line(line: str) -> bool:
    return line.strip().startswith(f"{FINISHING_LABEL}:")


def finishing_lines(details: str) -> list[str]:
    return [line.strip() for line in details.splitlines() if is_finishing_line(line)]


# What a finishing is, apart from where it goes («Tampondruck, auf Bügel, 1-farbig blau»: Tampondruck, 1-farbig blau): the words of its
# parts in a fixed order. Two colours of an article with the same text here are finished alike and share the setup.
def finishing_key(details: str) -> str:
    lines = []
    for line in finishing_lines(details):
        parts = _parts(line)
        kept = [
            part for index, part in enumerate(parts) if index == 0 or not (_PLACE.match(part) or (index == 1 and is_adverb_place(part)))
        ]
        lines.append(" ".join(sorted(set(_WORD.findall(" ".join(kept).casefold())) - _FILLER)))
    return " / ".join(sorted(lines))


# The details with these finishing lines in the place of their own; the other lines stay as they are. New ones go to the end of the first
# block, before notes that stand apart.
def with_finishing_lines(details: str, lines: list[str]) -> str:
    current = details.strip().splitlines()
    first = next((index for index, line in enumerate(current) if is_finishing_line(line)), None)
    if first is None:
        first = next((index for index, line in enumerate(current) if not line.strip()), len(current))
    before = [line for line in current[:first] if not is_finishing_line(line)]
    after = [line for line in current[first:] if not is_finishing_line(line)]
    return "\n".join([*before, *lines, *after]).strip()


# The logo the finishing lines name («Muster AG»-Logo), when they all name the same one.
def named_logo(details: Iterable[str]) -> str:
    logos = {part for text in details for line in finishing_lines(text) for part in _parts(line) if _LOGO.search(part)}
    return logos.pop() if len(logos) == 1 else ""


# The finishing lines for a chosen finishing (Tim, 15.12.2026: the text follows every change of the finishing): technique, position and
# number of colours come from the shop, the logo and further wishes (size, web link) from the text so far. The colours' names stay only
# while their number does. labels, places: one per finishing position; known_parts: the parts of all technique labels, which go with the
# old technique; logo: for a text that had no finishing yet. The same technique on two positions is one line, as the guide writes it.
def finishing_text_lines(labels: list[str], places: list[str], old_lines: list[str], known_parts: set[str], logo: str) -> list[str]:
    if len(set(labels)) == 1:
        groups = [(labels[0], places)]
    else:
        groups = [(label, places[index : index + 1]) for index, label in enumerate(labels)]
    lines = []
    for index, (label, group_places) in enumerate(groups):
        old = old_lines[min(index, len(old_lines) - 1)] if old_lines else ""
        line = _line(label, _parts(old)[1:] if old else [], known_parts, logo if not old else "")
        shown = [place for place in group_places if place]
        if shown:
            line = finishing_with_positions(line, shown)
        elif len(group_places) > 1:
            line = f"{line}, {len(group_places)} Positionen"
        lines.append(line)
    return lines


def _line(label: str, old_parts: list[str], known_parts: set[str], logo: str) -> str:
    parts = _parts(f"{FINISHING_LABEL}: {label}")
    old_colours = next((match for part in old_parts if (match := _COLOURS.match(part))), None)
    if old_colours is not None and old_colours.group(2):
        # «2-farbig Rot/Schwarz» keeps its colours with another 2-colour technique.
        parts = [f"{part} {old_colours.group(2)}" if part == f"{old_colours.group(1)}-farbig" else part for part in parts]
    kept = [
        part
        for index, part in enumerate(old_parts)
        if part not in known_parts and not _COLOURS.match(part) and not _PLACE.match(part) and not (index == 0 and is_adverb_place(part))
    ]
    return f"{FINISHING_LABEL}: {', '.join([*parts, *kept, *([logo] if logo else [])])}"


def _parts(line: str) -> list[str]:
    return finishing_parts(line.split(":", 1)[1] if is_finishing_line(line) else line)
