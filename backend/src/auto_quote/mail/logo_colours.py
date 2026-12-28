import colorsys
import io
import json
import re
from pathlib import Path

from loguru import logger

from auto_quote.documents.reader.isolated import DocumentReadError, read_isolated
from auto_quote.documents.reader.worker import PICTURE
from auto_quote.utils.untrusted import MAX_IMAGE_PIXELS


# Counts the print colours of a logo picture (PNG, JPG, GIF, BMP, WebP): the tool then quotes a print with that many colours instead
# of guessing one (Tim, 10.12.2026, R01: both logos red and black, quoted 1-farbig). SVG files are read for their fill and stroke
# colours (Tim, 11.12.2026, R03: a linked SVG logo, 2-farbig in the ERP); other vector files (AI, EPS, PDF) are not read.
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}
# Only the decoders for these are used, whatever the file really holds.
PICTURE_FORMATS = ("PNG", "JPEG", "MPO", "GIF", "BMP", "WEBP")
SVG_EXTENSION = ".svg"
MAX_SIDE = 600
# How much ink a pixel needs (0 paper, 1 full colour); lighter pixels are soft edges and are skipped.
MIN_INK = 0.35
# A pixel is its print colour mixed with the white paper, so the direction from white to the pixel stays the same at soft edges; two
# directions closer than this are one print colour (shades of the same red). Black and grey share a direction and count as one.
SAME_DIRECTION = 0.975
# A colour needs this share of the inked pixels to count; smaller ones are shadows or noise.
MIN_SHARE = 0.03
MAX_COLOURS = 6
MAX_SVG_BYTES = 5 * 1024 * 1024
# A lighter shade of the same colour is a print colour of its own when it fills areas (Tim, 10.12.2026, R02: dark and light green,
# quoted 2-farbig). A pixel is part of an area when its neighbours up to this distance have nearly its colour; soft edges never are.
AREA_REACH = 2
AREA_TOLERANCE = 20
# Area pixels are grouped by ink in steps of this size; a group with this share of the colour's area pixels, this far in ink from
# the stronger groups, is a shade of its own.
INK_STEP = 0.05
SHADE_SHARE = 0.1
SHADE_DISTANCE = 0.2


def count_logo_colours(file_name: str, data: bytes) -> tuple[int, list[str]] | None:
    if Path(file_name).suffix.lower() == SVG_EXTENSION:
        try:
            return count_svg_colours(data) if len(data) <= MAX_SVG_BYTES else None
        except ValueError as e:
            logger.warning(f"Logo {file_name} could not be read: {e}")
            return None
    if Path(file_name).suffix.lower() not in IMAGE_EXTENSIONS:
        return None
    # The picture is opened by a program of its own, like every other file from outside.
    try:
        counted = json.loads(read_isolated(PICTURE, data))
    # Any unreadable picture just has no colour count.
    except (DocumentReadError, OSError, ValueError) as e:
        logger.warning(f"Logo {file_name} could not be read: {e}")
        return None
    return (counted[0], counted[1]) if counted else None


# Runs in the reader program, see documents/reader/worker.py.
def count_picture_colours(data: bytes) -> tuple[int, list[str]] | None:
    from PIL import Image

    image = Image.open(io.BytesIO(data), formats=PICTURE_FORMATS)
    if image.width * image.height > MAX_IMAGE_PIXELS:
        raise ValueError(f"{image.width} x {image.height} pixels")
    image = image.convert("RGBA")
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    width, height = image.size
    pixels = image.load()
    # Each cluster: its direction, pixel count, the sum and count of its strongest pixels for the colour name, and its area pixels by ink.
    clusters: list[dict] = []
    inked = 0
    for y in range(height):
        for x in range(width):
            r, g, b, a = pixels[x, y]
            if a < 128:
                continue
            away = (255 - r, 255 - g, 255 - b)
            length = sum(channel * channel for channel in away) ** 0.5
            ink = length / (255 * 3**0.5)
            if max(away) / 255 < MIN_INK:
                continue
            direction = tuple(channel / length for channel in away)
            inked += 1
            cluster = next(
                (c for c in clusters if sum(p * q for p, q in zip(direction, c["direction"], strict=True)) >= SAME_DIRECTION), None
            )
            if cluster is None:
                cluster = {"direction": direction, "count": 0, "strong": [0, 0, 0], "strong_count": 0, "ink": 0.0, "areas": {}}
                clusters.append(cluster)
            cluster["count"] += 1
            if ink >= cluster["ink"] * 0.9:
                if ink > cluster["ink"]:
                    cluster["ink"] = ink
                cluster["strong"] = [cluster["strong"][0] + r, cluster["strong"][1] + g, cluster["strong"][2] + b]
                cluster["strong_count"] += 1
            if _in_area(pixels, x, y, width, height):
                level = round(max(away) / 255 / INK_STEP)
                area = cluster["areas"].setdefault(level, [0, 0, 0, 0])
                area[0], area[1], area[2], area[3] = area[0] + 1, area[1] + r, area[2] + g, area[3] + b
    if inked == 0:
        return None
    colours = sorted((c for c in clusters if c["count"] / inked >= MIN_SHARE), key=lambda c: -c["count"])
    names = []
    for colour in colours:
        name = colour_name(tuple(channel / colour["strong_count"] for channel in colour["strong"]))
        names.append(name)
        names.extend(f"Hell{name.lower()}" for _ in _lighter_shades(colour["areas"]))
    if not colours or len(names) > MAX_COLOURS:
        # A photo or a gradient: no print colour count.
        return None
    return len(names), list(dict.fromkeys(names))


# Whether the pixel lies inside an area of one colour, not on an edge.
def _in_area(pixels, x: int, y: int, width: int, height: int) -> bool:
    own = pixels[x, y][:3]
    for step in range(1, AREA_REACH + 1):
        for dx, dy in ((step, 0), (-step, 0), (0, step), (0, -step)):
            nx, ny = x + dx, y + dy
            if not (0 <= nx < width and 0 <= ny < height):
                return False
            if max(abs(p - q) for p, q in zip(pixels[nx, ny][:3], own, strict=True)) > AREA_TOLERANCE:
                return False
    return True


# The lighter shades of one colour that fill areas of their own (ink levels of its area pixels, strongest group first).
def _lighter_shades(areas: dict[int, list[int]]) -> list[int]:
    total = sum(area[0] for area in areas.values())
    if total == 0:
        return []
    shades: list[int] = []
    for level, area in sorted(areas.items(), key=lambda item: -item[1][0]):
        if area[0] / total < SHADE_SHARE:
            break
        if all(abs(level - other) * INK_STEP >= SHADE_DISTANCE for other in shades):
            shades.append(level)
    if not shades:
        return []
    strongest = max(shades)
    return [level for level in shades if level != strongest]


def colour_name(rgb: tuple[float, float, float]) -> str:
    r, g, b = (channel / 255 for channel in rgb)
    hue, lightness, saturation = colorsys.rgb_to_hls(r, g, b)
    if saturation < 0.18 or max(r, g, b) - min(r, g, b) < 0.12:
        return "Schwarz" if lightness < 0.22 else "Grau" if lightness < 0.85 else "Weiss"
    degrees = hue * 360
    # A dark orange is brown.
    if 15 <= degrees < 45 and lightness < 0.35:
        return "Braun"
    names = [(15, "Rot"), (45, "Orange"), (70, "Gelb"), (165, "Grün"), (200, "Türkis"), (255, "Blau"), (290, "Violett"), (340, "Pink")]
    return next((name for limit, name in names if degrees < limit), "Rot")


# The line the request gets for a logo, which the quote reads back (see LOGO_COLOURS_LINE in the quote controller).
def logo_colours_line(file_name: str, colours: tuple[int, list[str]]) -> str:
    count, names = colours
    return f"Logo «{file_name}»: {count} Druckfarbe{'n' if count != 1 else ''} erkannt ({', '.join(names)})"


# SVG: the colours its shapes are filled or outlined with (attributes, style attributes and the style sheet). Without any colour the
# shapes are black. Gradients and embedded pictures give no count, like photos. The text is searched, not parsed as XML.
_SVG_PAINT = re.compile(r"(?<![-\w])(?:fill|stroke)\s*[:=]\s*(?:[\"']\s*)?([^;\"'\s>}]+)", re.IGNORECASE)
_SVG_SHAPE = re.compile(r"<(?:path|rect|circle|ellipse|polygon|polyline|line|text)\b", re.IGNORECASE)
_SVG_NO_COUNT = re.compile(r"<(?:linearGradient|radialGradient|image|pattern)\b", re.IGNORECASE)
_HEX = re.compile(r"^#([0-9a-f]{3}|[0-9a-f]{6})$", re.IGNORECASE)
_RGB = re.compile(r"^rgba?\(\s*([\d.]+)(%?)\s*,\s*([\d.]+)(%?)\s*,\s*([\d.]+)(%?)", re.IGNORECASE)
_NAMED = {
    "black": (0, 0, 0),
    "white": (255, 255, 255),
    "red": (255, 0, 0),
    "green": (0, 128, 0),
    "blue": (0, 0, 255),
    "yellow": (255, 255, 0),
    "orange": (255, 165, 0),
    "gray": (128, 128, 128),
    "grey": (128, 128, 128),
    "navy": (0, 0, 128),
    "purple": (128, 0, 128),
}
# Paper: colours this light are not printed.
PAPER = 235


def count_svg_colours(data: bytes) -> tuple[int, list[str]] | None:
    text = data.decode("utf-8", errors="ignore")
    if "<svg" not in text.lower() or _SVG_NO_COUNT.search(text):
        return None
    colours: list[tuple[int, int, int]] = []
    for value in _SVG_PAINT.findall(text):
        rgb = _svg_colour(value)
        if rgb is None or min(rgb) > PAPER:
            continue
        if all(max(abs(p - q) for p, q in zip(rgb, other, strict=True)) > AREA_TOLERANCE for other in colours):
            colours.append(rgb)
            if len(colours) > MAX_COLOURS:
                return None
    if not colours:
        return (1, ["Schwarz"]) if _SVG_SHAPE.search(text) else None
    names: list[str] = []
    # Stronger colours first; a lighter colour with the name of one already counted is its light shade («Hellgrün»).
    for rgb in sorted(colours, key=lambda rgb: sum(rgb)):
        name = colour_name(rgb)
        names.append(f"Hell{name.lower()}" if name in names else name)
    if len(names) > MAX_COLOURS:
        return None
    return len(names), list(dict.fromkeys(names))


def _svg_colour(value: str) -> tuple[int, int, int] | None:
    value = value.strip().lower()
    if match := _HEX.match(value):
        digits = match.group(1)
        if len(digits) == 3:
            digits = "".join(digit * 2 for digit in digits)
        return int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16)
    if match := _RGB.match(value):
        channels = []
        for number, percent in (match.group(1, 2), match.group(3, 4), match.group(5, 6)):
            channels.append(round(float(number) * 2.55) if percent else round(float(number)))
        return channels[0], channels[1], channels[2]
    return _NAMED.get(value)
