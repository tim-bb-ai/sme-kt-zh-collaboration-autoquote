import ipaddress
import socket
import urllib.request
from urllib.parse import urlparse


# Pages and pictures are fetched from public addresses only: a link in a mail or a typed address must never reach a machine in the
# company's own network, whose content would then be read or sent to a model.
def is_public_url(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(parsed.hostname, parsed.port or None)}
    except OSError:
        return False
    return bool(addresses) and all(ipaddress.ip_address(address.split("%")[0]).is_global for address in addresses)


# Follows a redirect only to another public address.
class PublicRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not is_public_url(newurl):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)
