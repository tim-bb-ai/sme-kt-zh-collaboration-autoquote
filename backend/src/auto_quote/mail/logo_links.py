import re
import urllib.request
from pathlib import PurePosixPath
from urllib.parse import unquote, urlparse

from loguru import logger

from auto_quote.utils.public_url import is_public_url, open_public_url, read_limited


# A logo the customer only links in the mail («Unser Firmenlogo finden Sie hier: https://…/logo.svg») is fetched like an attachment,
# so its print colours are counted locally (Tim, 11.12.2026, R03: «ja wenn es technisch geht und keine kosten verursacht»). Only
# picture links are fetched, from public addresses, small and with a short timeout; nothing goes to a model.
LOGO_EXTENSIONS = {".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp"}
MAX_LINKS = 3
MAX_BYTES = 5 * 1024 * 1024
TIMEOUT_SECONDS = 10
_URL = re.compile(r"https?://[^\s<>\"'«»()\[\]]+", re.IGNORECASE)
_TRAILING = ".,;:!?"


# The picture links of a mail text, in order, without repeats.
def find_logo_links(text: str) -> list[str]:
    links: list[str] = []
    for match in _URL.finditer(text):
        url = match.group(0).rstrip(_TRAILING)
        if _path(url).suffix.lower() in LOGO_EXTENSIONS and url not in links:
            links.append(url)
    return links[:MAX_LINKS]


# The file name and content of a linked picture; None when it cannot be fetched or is not a public picture of a sensible size.
def download_logo(url: str) -> tuple[str, bytes] | None:
    if not is_public_url(url):
        logger.info(f"Logo link {url} skipped: not a public address")
        return None
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Auto Quote logo fetch)"})
    try:
        with open_public_url(request, timeout=TIMEOUT_SECONDS) as response:
            data = read_limited(response, MAX_BYTES + 1)
            content_type = response.headers.get_content_type()
    # A link that cannot be fetched just brings no logo.
    except Exception as e:
        logger.info(f"Logo link {url} could not be fetched: {e}")
        return None
    if len(data) > MAX_BYTES or not data or not (content_type.startswith("image/") or content_type == "application/octet-stream"):
        logger.info(f"Logo link {url} skipped: {content_type}, {len(data)} bytes")
        return None
    name = PurePosixPath(unquote(str(_path(url)))).name or "logo"
    return name, data


# The path of an address; empty for one that is written wrongly.
def _path(url: str) -> PurePosixPath:
    try:
        return PurePosixPath(urlparse(url).path)
    except ValueError:
        return PurePosixPath()
