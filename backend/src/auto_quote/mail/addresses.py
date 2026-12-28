import re


# Addresses of the company itself (e.g. a salesperson who forwards a customer mail or writes one down) are not the customer.
def is_own_address(email: str, own_domains: list[str]) -> bool:
    domain = email.rpartition("@")[2].strip().lower()
    return bool(domain) and any(domain == own.lower() or domain.endswith("." + own.lower()) for own in own_domains if own)


# Senders nobody reads, e.g. the web form of a site: the customer is the one the mail text names.
_NO_REPLY_NAMES = ("noreply", "donotreply", "nichtantworten", "keineantwort", "nepasrepondre", "nonrispondere", "mailerdaemon")


def is_no_reply_address(email: str) -> bool:
    name = re.sub(r"[^a-z]", "", email.rpartition("@")[0].lower())
    return any(part in name for part in _NO_REPLY_NAMES)
