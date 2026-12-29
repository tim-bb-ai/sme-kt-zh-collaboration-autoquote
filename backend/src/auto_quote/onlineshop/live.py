import json
import math
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from loguru import logger

from auto_quote.onlineshop.models import LeadTime, PriceTier, ShopArticle, ShopVariant
from auto_quote.utils.public_url import read_limited


# Today's sales prices, stock and delivery times from bbtrading.ch, read the way the shop's own product page reads them (checked 27.11.2026):
#   - the product page /shop/<slug of the shop name>-<article number with "-">?variant=<variant> holds the shop's product id,
#   - /nextag/api/product/load?productId=<id> returns the price tiers of every variant (custom_product_prices_sales), its stock and
#     delivery time, and the holidays the shop leaves out,
#   - /product/api/printdata?productNumber=<variant> returns per print position the techniques with price tiers, setup, handling and
#     print time.
# These are the endpoints of the shop's configurator, not a documented interface; they only carry sales prices in CHF (the purchase
# prices are empty). The export can be days old (the shop re-prices EUR/USD articles when the exchange rate changes, 26.11.2026), so
# shop articles are priced from these prices; the export is the fallback when the shop cannot be reached.

_PRODUCT_ID = re.compile(r'redirectParameters\[productId\]" type="hidden" value="([0-9a-f]+)"')
_USER_AGENT = "Mozilla/5.0 (compatible; AutoQuote/1.0)"
# A failed lookup is not repeated for this long, so a shop that is down does not slow every line down.
_FAILURE_SECONDS = 300
# Far above the largest product page.
MAX_ANSWER_BYTES = 20 * 1024 * 1024
# The type the shop gives a technique whose setup counts per print colour.
PER_COLOUR_TYPE = "NumberOfColours"


@dataclass
class LiveTechnique:
    tiers: list[PriceTier]
    setup: float
    # Handling fee per position as the shop charges it, in CHF (the supplier's fee × handling_factor).
    handling: float
    # The setup is per print colour: the shop charges it once per colour (Tim, 10.12.2026, R02: 2-farbig = 2 × the setup).
    per_colour: bool = False
    lead_times: list[LeadTime] = field(default_factory=list)


# Stock and delivery time of a variant as the shop shows them today.
@dataclass
class LiveVariant:
    # None when the shop keeps no stock of it («Meistens ab Lager lieferbar»).
    stock: float | None = None
    stock_incoming: float | None = None
    stock_incoming_date: str = ""
    lead_times: list[LeadTime] = field(default_factory=list)
    transport_days: int = 0
    # Days the shop adds to every order at the moment (custom_product_lieferzeit_zusatz).
    extra_days: int = 0
    dropshipping: bool = False


@dataclass
class LiveArticle:
    fetched_at: datetime
    tiers: dict[str, list[PriceTier]]
    variants: dict[str, LiveVariant]
    holidays: frozenset[date] = frozenset()
    # How many days an article sent directly by the supplier takes less (negative).
    dropshipping_days: int = 0


@dataclass
class LivePrices:
    fetched_at: datetime
    # None when the article page or its prices could not be read; the techniques may still be there.
    article_tiers: list[PriceTier] | None
    techniques: dict[str, LiveTechnique] = field(default_factory=dict)
    variant: LiveVariant | None = None
    article: LiveArticle | None = None


class LiveShopPrices:
    # product_id_file keeps the shop's product id per article (stable), so the large product page is read only once per article.
    def __init__(self, base_url: str = "https://bbtrading.ch", timeout_seconds: float = 8.0, product_id_file: Path | None = None):
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.product_id_file = product_id_file
        self._lock = threading.Lock()
        self._product_ids: dict[str, str] = self._read_product_ids()
        self._articles: dict[str, tuple[float, LiveArticle]] = {}
        self._techniques: dict[str, tuple[float, dict[str, LiveTechnique]]] = {}
        self._failed: dict[str, float] = {}

    # The prices of one variant, from the cache if they are younger than cache_minutes; None if nothing could be read.
    def get(self, article: ShopArticle, variant: ShopVariant, cache_minutes: float) -> LivePrices | None:
        max_age = cache_minutes * 60
        loaded = self.get_article(article, variant, cache_minutes)
        techniques = self._cached(self._techniques, variant.sku, max_age)
        if techniques is None:
            techniques = self._load_techniques(variant)
        if loaded is None and techniques is None:
            return None
        oldest = min(stamp for stamp in (self._stamp(self._articles, article.sku), self._stamp(self._techniques, variant.sku)) if stamp)
        return LivePrices(
            fetched_at=datetime.fromtimestamp(oldest),
            article_tiers=loaded.tiers.get(variant.sku) if loaded is not None else None,
            techniques=techniques or {},
            variant=loaded.variants.get(variant.sku) if loaded is not None else None,
            article=loaded,
        )

    # Prices, stock and delivery times of all variants of an article; variant only opens the product page.
    def get_article(self, article: ShopArticle, variant: ShopVariant, cache_minutes: float) -> LiveArticle | None:
        return self._cached(self._articles, article.sku, cache_minutes * 60) or self._load_article(article, variant)

    def _load_article(self, article: ShopArticle, variant: ShopVariant) -> LiveArticle | None:
        known = self._product_ids.get(article.sku)
        product_id = known or self._find_product_id(article, variant)
        if product_id is None:
            return None
        data = self._get_json(f"/nextag/api/product/load?productId={product_id}&language=de-DE", key=f"load:{article.sku}")
        if data is None and known:
            # The article may have a new id in the shop: look it up again once.
            with self._lock:
                self._product_ids.pop(article.sku, None)
                self._failed.pop(f"load:{article.sku}", None)
            product_id = self._find_product_id(article, variant)
            data = (
                self._get_json(f"/nextag/api/product/load?productId={product_id}&language=de-DE", key=f"load:{article.sku}")
                if product_id
                else None
            )
        if data is None:
            return None
        payload = data.get("data") or {}
        variants = payload.get("varianten") or []
        variants = list(variants.values()) if isinstance(variants, dict) else list(variants)
        tiers, stocks = {}, {}
        for item in [payload.get("product"), *variants]:
            if not isinstance(item, dict) or not item.get("productNumber"):
                continue
            values = {**(item.get("customFields") or {}), **{key: value for key, value in item.items() if value is not None}}
            prices = _items(values.get("custom_product_prices_sales"))
            if prices:
                tiers[item["productNumber"]] = _tiers(prices)
            stocks[item["productNumber"]] = _live_variant(values)
        loaded = LiveArticle(
            fetched_at=datetime.now(),
            tiers=tiers,
            variants=stocks,
            holidays=_holidays(payload.get("holidays")),
            dropshipping_days=int(_number(payload.get("dropshippingDeliveryTimeOffset"))),
        )
        self._store(self._articles, article.sku, loaded)
        return loaded

    def _find_product_id(self, article: ShopArticle, variant: ShopVariant) -> str | None:
        number = article.sku.replace("_", "-")
        for slug in dict.fromkeys(_slugs(article.name)):
            path = f"/shop/{slug}-{number}?variant={urllib.parse.quote(variant.sku)}"
            html = self._get(path, key=f"page:{path}")
            match = _PRODUCT_ID.search(html) if html else None
            if match is not None:
                with self._lock:
                    self._product_ids[article.sku] = match.group(1)
                self._write_product_ids()
                return match.group(1)
        logger.warning(f"Shop page of {article.sku} not found; article price from the export")
        return None

    def _read_product_ids(self) -> dict[str, str]:
        if self.product_id_file is None or not self.product_id_file.is_file():
            return {}
        try:
            return json.loads(self.product_id_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            logger.warning(f"Shop product ids not readable ({self.product_id_file}): {e}")
            return {}

    def _write_product_ids(self) -> None:
        if self.product_id_file is None:
            return
        with self._lock:
            text = json.dumps(self._product_ids, indent=0)
        try:
            self.product_id_file.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.product_id_file.with_suffix(".tmp")
            temporary.write_text(text, encoding="utf-8")
            temporary.replace(self.product_id_file)
        except OSError as e:
            logger.warning(f"Shop product ids not saved ({self.product_id_file}): {e}")

    def _load_techniques(self, variant: ShopVariant) -> dict[str, LiveTechnique] | None:
        data = self._get_json(f"/product/api/printdata?productNumber={urllib.parse.quote(variant.sku)}", key=f"print:{variant.sku}")
        if data is None:
            return None
        techniques: dict[str, LiveTechnique] = {}
        for position in data.values() if isinstance(data, dict) else []:
            if not isinstance(position, dict):
                continue
            for group in (position.get("drucktechniken") or {}).values():
                for technique in group.get("techniken") or []:
                    code = technique.get("technikCodeFull")
                    if code and code not in techniques:
                        techniques[code] = LiveTechnique(
                            tiers=_tiers(technique.get("prices") or []),
                            setup=_number(technique.get("setupcosts")),
                            handling=_number(technique.get("handlingfee")),
                            per_colour=technique.get("type") == PER_COLOUR_TYPE,
                            lead_times=_lead_times(technique.get("lieferzeit_drucktechnik"), "ab", "tage"),
                        )
        self._store(self._techniques, variant.sku, techniques)
        return techniques

    def _get_json(self, path: str, key: str) -> dict | None:
        text = self._get(path, key)
        if text is None:
            return None
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            logger.warning(f"Shop answer is no JSON: {path}")
            self._fail(key)
            return None
        return data if isinstance(data, dict) else None

    def _get(self, path: str, key: str) -> str | None:
        with self._lock:
            failed = self._failed.get(key)
        if failed is not None and time.time() - failed < _FAILURE_SECONDS:
            return None
        request = urllib.request.Request(self.base_url + path, headers={"User-Agent": _USER_AGENT, "Accept-Language": "de-CH"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                return read_limited(response, MAX_ANSWER_BYTES).decode("utf-8")
        except urllib.error.HTTPError as e:
            if e.code != 404:
                logger.warning(f"Shop prices not readable ({path}): {e}")
            self._fail(key)
            return None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            logger.warning(f"Shop prices not readable ({path}): {e}")
            self._fail(key)
            return None

    def _fail(self, key: str) -> None:
        with self._lock:
            self._failed[key] = time.time()

    def _cached(self, cache: dict, key: str, max_age: float):
        with self._lock:
            entry = cache.get(key)
        if entry is None or time.time() - entry[0] > max_age:
            return None
        return entry[1]

    def _stamp(self, cache: dict, key: str) -> float | None:
        with self._lock:
            entry = cache.get(key)
        return entry[0] if entry else None

    def _store(self, cache: dict, key: str, value) -> None:
        with self._lock:
            cache[key] = (time.time(), value)


def _tiers(prices: list[dict]) -> list[PriceTier]:
    tiers = [PriceTier(from_quantity=_number(item.get("from")), price=round(_number(item.get("price")), 2)) for item in prices]
    return sorted((tier for tier in tiers if tier.price > 0), key=lambda tier: tier.from_quantity)


# A list of the shop's answer, sent as a list or as its JSON text; anything else is none.
def _items(value) -> list[dict]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return []
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _lead_times(value, from_key: str, days_key: str) -> list[LeadTime]:
    items = [item for item in _items(value) if item.get(from_key) is not None and item.get(days_key) is not None]
    return [LeadTime(from_quantity=_number(item[from_key]), days=_number(item[days_key])) for item in items]


def _live_variant(values: dict) -> LiveVariant:
    kept = values.get("custom_product_lagerverwaltung") is True
    return LiveVariant(
        stock=_number(values.get("stock")) if kept else None,
        stock_incoming=(_number(values.get("custom_product_stock_incoming")) or None) if kept else None,
        stock_incoming_date=str(values.get("custom_product_stock_incoming_date") or "")[:10] if kept else "",
        lead_times=_lead_times(values.get("custom_product_lieferfristen"), "from", "days"),
        transport_days=max(0, int(_number(values.get("custom_product_laufzeit_transport")))),
        extra_days=max(0, int(_number(values.get("custom_product_lieferzeit_zusatz")))),
        dropshipping=bool(values.get("dropshipping_capable")),
    )


# «26.3.2027» as dates; what is no date is left out.
def _holidays(values) -> frozenset[date]:
    found = set()
    for value in values if isinstance(values, list) else []:
        try:
            found.add(datetime.strptime(str(value).strip(), "%d.%m.%Y").date())
        except ValueError:
            continue
    return frozenset(found)


def _number(value) -> float:
    try:
        number = float(value or 0)
    except TypeError, ValueError:
        return 0.0
    return number if math.isfinite(number) else 0.0


# The shop's URL slugs of a product name, the most likely first. Read from the shop's links (27.11.2026): umlauts and Nordic letters are
# written out, "°" becomes "0" and dots stay ("Mahler&Co. Bio" -> "mahler-co.-bio", "Ø 2,5 cm" -> "oe-2-5-cm", "360°" -> "3600",
# "Blåkläder®" -> "blaaklaeder"). The second slug, without dots, is tried when the first page does not exist.
_LETTERS = (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss"), ("ø", "oe"), ("å", "aa"), ("æ", "ae"), ("°", "0"))


def _slugs(name: str) -> list[str]:
    text = name.lower()
    for letter, replacement in _LETTERS:
        text = text.replace(letter, replacement)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return [re.sub(r"[^a-z0-9.]+", "-", text).strip("-"), re.sub(r"[^a-z0-9]+", "-", text).strip("-")]
