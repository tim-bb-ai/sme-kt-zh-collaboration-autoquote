import ipaddress
import re
import socket
import urllib.request
from pathlib import PurePosixPath
from urllib.parse import unquote, urlparse

from loguru import logger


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
        if PurePosixPath(urlparse(url).path).suffix.lower() in LOGO_EXTENSIONS and url not in links:
            links.append(url)
    return links[:MAX_LINKS]


# The file name and content of a linked picture; None when it cannot be fetched or is not a public picture of a sensible size.
def download_logo(url: str) -> tuple[str, bytes] | None:
    if not _is_public(url):
        logger.info(f"Logo link {url} skipped: not a public address")
        return None
    opener = urllib.request.build_opener(_PublicRedirects())
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Auto Quote logo fetch)"})
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            data = response.read(MAX_BYTES + 1)
            content_type = response.headers.get_content_type()
    # A link that cannot be fetched just brings no logo.
    except Exception as e:
        logger.info(f"Logo link {url} could not be fetched: {e}")
        return None
    if len(data) > MAX_BYTES or not data or not (content_type.startswith("image/") or content_type == "application/octet-stream"):
        logger.info(f"Logo link {url} skipped: {content_type}, {len(data)} bytes")
        return None
    name = PurePosixPath(unquote(urlparse(url).path)).name or "logo"
    return name, data


def _is_public(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(parsed.hostname, parsed.port or None)}
    except OSError:
        return False
    return bool(addresses) and all(ipaddress.ip_address(address.split("%")[0]).is_global for address in addresses)


# Follows a redirect only to another public address.
class _PublicRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _is_public(newurl):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)
