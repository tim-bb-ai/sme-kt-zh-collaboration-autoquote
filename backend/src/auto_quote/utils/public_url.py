import http.client
import ipaddress
import socket
import time
import urllib.request
from urllib.parse import urlparse


DOWNLOAD_SECONDS = 20
_CHUNK_BYTES = 64 * 1024
# Addresses that carry another one inside: an IPv4 machine reached through IPv6.
_WRAPPED_NETWORKS = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("::/96"))


# Pages and pictures are fetched from public addresses only: a link in a mail or a typed address must never reach a machine in the
# company's own network, whose content would then be read or sent to a model.
def is_public_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None or "\\" in url:
            return False
        addresses = {info[4][0] for info in socket.getaddrinfo(parsed.hostname, parsed.port or None)}
    except OSError, ValueError:
        return False
    return bool(addresses) and all(_is_public_address(address) for address in addresses)


# Opens the address like urlopen. Each redirect is checked, and so is the machine the connection really ends at: a name can lead
# elsewhere a moment after it was checked. Through a proxy the proxy makes the connection, so only the name can be checked.
def open_public_url(request: urllib.request.Request, timeout: float):
    if not is_public_url(request.full_url):
        raise ValueError("Not a public address")
    handlers: list[urllib.request.BaseHandler] = [_PublicRedirects()]
    if not urllib.request.getproxies():
        handlers += [_PublicHTTPHandler(), _PublicHTTPSHandler()]
    return urllib.request.build_opener(*handlers).open(request, timeout=timeout)


# The answer up to the size given; a server that sends drop by drop is given up after a while.
def read_limited(response, max_bytes: int) -> bytes:
    deadline = time.monotonic() + DOWNLOAD_SECONDS
    data = bytearray()
    while len(data) < max_bytes and (chunk := response.read1(min(_CHUNK_BYTES, max_bytes - len(data)))):
        data += chunk
        if time.monotonic() > deadline:
            raise TimeoutError("The download takes too long")
    return bytes(data)


def _is_public_address(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address):
        if any(ip in network for network in _WRAPPED_NETWORKS):
            return False
        ip = ip.ipv4_mapped or ip.sixtofour or ip
    return ip.is_global and not ip.is_multicast


class _PublicRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not is_public_url(newurl):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _connect_public(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None, **kwargs):
    connection = socket.create_connection(address, timeout, source_address, **kwargs)
    if not _is_public_address(connection.getpeername()[0]):
        connection.close()
        raise OSError("Not a public address")
    return connection


# http.client opens its connection through this attribute.
class _PublicHTTPConnection(http.client.HTTPConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = _connect_public


class _PublicHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = _connect_public


class _PublicHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_PublicHTTPConnection, req)


class _PublicHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_PublicHTTPSConnection, req, context=self._context)
