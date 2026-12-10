import colorsys
import io
from pathlib import Path

from loguru import logger


# Counts the print colours of a logo picture (PNG, JPG, GIF, BMP, WebP): the tool then quotes a print with that many colours instead
# of guessing one (Tim, 10.12.2026, R01: both logos red and black, quoted 1-farbig). Vector files (AI, EPS, PDF, SVG) are not read.
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}
MAX_SIDE = 600
# How much ink a pixel needs (0 paper, 1 full colour); lighter pixels are soft edges and are skipped.
MIN_INK = 0.35
# A pixel is its print colour mixed with the white paper, so the direction from white to the pixel stays the same at soft edges; two
# directions closer than this are one print colour (shades of the same red). Black and grey share a direction and count as one.
SAME_DIRECTION = 0.975
# A colour needs this share of the inked pixels to count; smaller ones are shadows or noise.
MIN_SHARE = 0.03
MAX_COLOURS = 6


def count_logo_colours(file_name: str, data: bytes) -> tuple[int, list[str]] | None:
    if Path(file_name).suffix.lower() not in IMAGE_EXTENSIONS:
        return None
    try:
        from PIL import Image

        image = Image.open(io.BytesIO(data)).convert("RGBA")
    # Any unreadable picture just has no colour count.
    except Exception as e:
        logger.warning(f"Logo {file_name} could not be read: {e}")
        return None
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    # Each cluster: its direction, pixel count, and the sum and count of its strongest pixels for the colour name.
    clusters: list[dict] = []
    inked = 0
    for r, g, b, a in image.getdata():
        if a < 128:
            continue
        away = (255 - r, 255 - g, 255 - b)
        length = sum(channel * channel for channel in away) ** 0.5
        ink = length / (255 * 3**0.5)
        if max(away) / 255 < MIN_INK:
            continue
        direction = tuple(channel / length for channel in away)
        inked += 1
        cluster = next((c for c in clusters if sum(x * y for x, y in zip(direction, c["direction"], strict=True)) >= SAME_DIRECTION), None)
        if cluster is None:
            cluster = {"direction": direction, "count": 0, "strong": [0, 0, 0], "strong_count": 0, "ink": 0.0}
            clusters.append(cluster)
        cluster["count"] += 1
        if ink >= cluster["ink"] * 0.9:
            if ink > cluster["ink"]:
                cluster["ink"] = ink
            cluster["strong"] = [cluster["strong"][0] + r, cluster["strong"][1] + g, cluster["strong"][2] + b]
            cluster["strong_count"] += 1
    if inked == 0:
        return None
    colours = sorted((c for c in clusters if c["count"] / inked >= MIN_SHARE), key=lambda c: -c["count"])
    if not colours or len(colours) > MAX_COLOURS:
        # A photo or a gradient: no print colour count.
        return None
    names = [colour_name(tuple(channel / c["strong_count"] for channel in c["strong"])) for c in colours]
    return len(colours), list(dict.fromkeys(names))


def colour_name(rgb: tuple[float, float, float]) -> str:
    r, g, b = (channel / 255 for channel in rgb)
    hue, lightness, saturation = colorsys.rgb_to_hls(r, g, b)
    if saturation < 0.18 or max(r, g, b) - min(r, g, b) < 0.12:
        return "Schwarz" if lightness < 0.22 else "Grau" if lightness < 0.85 else "Weiss"
    degrees = hue * 360
    names = [(15, "Rot"), (45, "Orange"), (70, "Gelb"), (165, "Grün"), (200, "Türkis"), (255, "Blau"), (290, "Violett"), (340, "Pink")]
    return next((name for limit, name in names if degrees < limit), "Rot")


# The line the request gets for a logo, which the quote reads back (see LOGO_COLOURS_LINE in the quote controller).
def logo_colours_line(file_name: str, colours: tuple[int, list[str]]) -> str:
    count, names = colours
    return f"Logo «{file_name}»: {count} Druckfarbe{'n' if count != 1 else ''} erkannt ({', '.join(names)})"
