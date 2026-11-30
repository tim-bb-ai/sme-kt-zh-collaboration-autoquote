# Addresses of the company itself (e.g. a salesperson who forwards a customer mail or writes one down) are not the customer.
def is_own_address(email: str, own_domains: list[str]) -> bool:
    domain = email.rpartition("@")[2].strip().lower()
    return bool(domain) and any(domain == own.lower() or domain.endswith("." + own.lower()) for own in own_domains if own)
