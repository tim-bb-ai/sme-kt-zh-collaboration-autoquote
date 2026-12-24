import asyncio
import base64
import html
import http.client
import json
import math
import mimetypes
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePath

from loguru import logger

from auto_quote.controllers.supplier_directory import SupplierDirectory
from auto_quote.controllers.supplier_discounts import SupplierDiscounts
from auto_quote.documents.reader.document_reader import DocumentReader, DocumentType
from auto_quote.errors import NotFoundError
from auto_quote.llm.llm import LLM, LLMMessage, LLMRole
from auto_quote.mail.attachments import is_image, read_attachment_text, safe_file_name
from auto_quote.mail.reader import MAIL_EXTENSIONS, MailReadError, read_mail
from auto_quote.models.extraction import ExtractionDatabase
from auto_quote.models.quote_calculation import (
    CARTON_SUFFIX,
    FINISHING_SUFFIX,
    HANDLING_SUFFIX,
    SETUP_SUFFIX,
    TRANSPORT_SUFFIX,
    CalculatedComponent,
    CalculationComponent,
    ComponentGroup,
)
from auto_quote.models.supplier_article import (
    SourceCheck,
    SourceCheckRow,
    SupplierArticleData,
    SupplierArticleReadResult,
    SupplierCost,
    SupplierFactors,
    SupplierPriceTier,
)
from auto_quote.price_lists.calculation import EXCHANGE_RATE_LABEL, SUPPLIER_FACTOR_LABEL, calculate_components, sales_price
from auto_quote.utils.json_schema import build_strict_object
from auto_quote.utils.markup import drop_elements, drop_tags
from auto_quote.utils.public_url import is_public_url, open_public_url, read_limited
from auto_quote.utils.untrusted import tame_text


CHF = "CHF"
SOURCE_URL = "URL mit Screenshot"
SOURCE_OFFER = "Lieferantenofferte"
ARTICLE_POSITION = 10
USER_AGENT = "Mozilla/5.0 (compatible; AutoQuote/1.0)"
PAGE_TIMEOUT_SECONDS = 15
MAX_PAGE_CHARS = 15_000
MAX_OFFER_CHARS = 30_000
MAX_IMAGES = 8
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
_SPACE = re.compile(r"[ \t\r\f\v]+")
_BLANK_LINES = re.compile(r"\n\s*\n+")

READ_SYSTEM_PROMPT = (
    "You read supplier articles for bb trading werbeartikel ag, a Swiss supplier of promotional products. The input is a supplier's "
    "product page (text) with screenshots of its prices, or a supplier's offer. Return every article the salesperson could quote; "
    "usually it is one.\n"
    "- Prices are the supplier's purchase prices (EK) per piece, exactly as shown, in the currency shown (CHF, EUR, USD or GBP). Never "
    "invent a price; leave a list empty when no price is visible and say so in notes.\n"
    "- price_tiers: the article price per piece by quantity («ab 100 Stk.» is from_quantity 100). A single price is one tier from 0.\n"
    "- costs: print or finishing prices per piece (per_piece true, one entry per quantity tier) and one-off costs for the order such as "
    "setup, film, cliché, screen or digitising (per_piece false, from_quantity 0). Use the supplier's wording, in German. A cost per "
    "carton or box (e.g. labels per carton) has per_carton true and per_piece false; then give pieces_per_carton from the packing unit. "
    "discountable false when the offer excludes the cost from its discount (e.g. «nicht rabattierbar»). Freight «auf Anfrage» is no "
    "cost: say so in notes. Freight or shipping per piece or per 1000 pieces is a cost per piece; give its label as written (e.g. "
    "«Transportkosten»).\n"
    "- A price calculator on the page (one quantity, amounts for that quantity, e.g. for 100 pieces «Druckposition 170.00» made of "
    "«Vorkosten 50.00» and «Druckkosten 120.00», «Handling 10.00», «Produktpreis 200.00», «Total 380.00»): take the parts, never a "
    "line that adds up others (a print position, a subtotal, the total). Divide amounts that grow with the quantity by that quantity: "
    "the product price into price_tiers (from that quantity), print costs into costs per piece. Setup, «Vorkosten» and handling are "
    "one-off costs (per_piece false). Give that quantity as calculator_quantity and the total as shown (without VAT) as "
    "calculator_total, null when the page shows no total. Say in notes that the prices come from a calculator for that quantity. A "
    "print position shown "
    "only as its sum (its parts folded away, e.g. «Druckposition 1: SIDE 1 62.00») is still a print cost, never leave it out: take "
    "the sum divided by the quantity as a print cost per piece, labelled with the position as shown (e.g. «Druckposition 1: SIDE 1»), "
    "and say in notes that setup and print costs were not shown apart, so the price per piece includes the setup for that quantity "
    "(unfold the print position for the exact parts).\n"
    "- optional true for a cost the offer names as an option or alternative («optional», «wahlweise», «alternativ», «bei Bedarf», "
    "«nach Absprache», «auf Wunsch»), for samples and for charges by time (per hour, per quarter hour). counted: true for every cost "
    "that is not optional; for an optional cost true only when the customer's request (given below the offer) asks for it, and of "
    "alternatives (e.g. two kinds of bag) only the one that fits the request best. A print or finishing position the offer, page or "
    "calculator shows for the article is always counted (counted true), also when the request does not name it; of alternative "
    "techniques count the one that fits the request best. shared true for a one-off cost the offer names "
    "once for several articles together (one setup line below all articles) instead of per article; give it with each article.\n"
    "- food true for food and drinks (sweets, chocolate, snacks, bars, drinks). customs_tariff: the customs tariff number when the "
    "offer gives one (e.g. «Zolltarifnummer 1234 5678» is «1234.5678»), else empty.\n"
    "- discount_percent: a reseller discount the offer grants on its prices (e.g. «Wiederverkäuferrabatt 20 %» is 20), else 0. Keep "
    "all prices as shown, before the discount.\n"
    "- name: a short German article title, the brand for branded goods (e.g. «<Marke> Taschenmesser»), without model names and "
    "marketing words. description_lines: German, one attribute per line as «Label: Wert», with these labels where the offer gives "
    "the value: «Material:» (textiles in percent, e.g. «100% Polyester»), «Grösse:» (cm, «Ø» for a diameter), «Inhalt:» (ml or l), "
    "«Details:» (one very short sentence with the small features that round the article off but are not worth a line each, e.g. "
    "«Details: Mit Karabiner und Innenfach»), «Verpackung:» (e.g. «Polybeutel», not «in Polybeutel»). Material, details and "
    "packaging are mandatory: give them whenever the offer or page tells them, never guess. A capital letter after each colon. "
    "Product attributes customers need, each on its own line: "
    "food «Mindesthaltbarkeit:», «Geschmack:»; food contact «Spülmaschinenfest:», «Mikrowellenfest:» (Ja/Nein), «Hält warm (h):», "
    "«Hält kühl (h):»; textiles and bags «Grammatur/Gewicht:», «Geschlecht:», «Grösse Textilien:» (e.g. «XS – 2XL»), «Oeko Tex "
    "Zertifizierungsnummer:»; electronics «Batterie inkludiert:», «Kapazität mAh:», «Input:», «Output:»; pens «Minenfarbe:»; "
    "office «Format:»; sunglasses «UV 400-Filter:»; umbrellas «Windproof:». Certificate numbers (FSC, Oeko-Tex) stay. Only "
    "the offered version when the offer lists choices. No colours (they go in colours), no finishing (it goes in finishing_text) "
    "and no prices in the text.\n"
    "- finishing_text: when the article has a print or finishing (in the offer, page, calculator or the request), one German line "
    "«Veredelung: <technique>, <position>, <colours>, «<name>»-Logo <size>, <further details>» as precisely as the offer and the "
    "request tell where and how it is printed: technique (e.g. Tampondruck, Siebdruck, Gravur, Stickerei, Digitaldruck); position "
    "in German (e.g. «auf Vorderseite», «auf linker Brust»; when unknown «1-seitig», when known no «1-seitig»; a supplier's position "
    "code without a place, e.g. «SIDE 1» or «Position 1», is «1-seitig»); number of colours with the colours when known (e.g. "
    "«1-farbig Dunkelblau», «4-farbig Euroskala»); the customer's logo or motif as «<name>»-Logo when the request names the customer "
    "or logo (never a name the request does not give); the print size or length (e.g. «ca. 4 cm lang», «40 x 20 mm»); leave out what "
    "is not known, never guess. Examples: «Veredelung: Siebdruck, 1-seitig, 1-farbig», «Veredelung: Tampondruck, auf Vorderseite, "
    "1-farbig Dunkelblau, «XY»-Logo ca. 4 cm breit». Empty when there is no print.\n"
    "- colours: the colours offered, in German. article_number: the supplier's article number. supplier_name: the supplier "
    "(company), not the brand, when it can be told.\n"
    "- calculator_quantity and calculator_total: only for a price calculator (see above), else null.\n"
    "- min_quantity: the minimum order quantity when given, else null. delivery_time: as written, else empty.\n"
    "- Packing, only when the offer or page gives it (else null, never guess): pieces_per_carton from the packing unit («VE 50», "
    "«Karton à 100 Stk.»); the shipping carton's outer size in cm (carton_length_cm, carton_width_cm, carton_height_cm; convert mm "
    "and m) and its gross weight in kg (carton_weight_kg); piece_weight_kg, the weight of one piece in kg (convert g). An inner box "
    "or a gift box is not the shipping carton.\n"
    "- notes: short German remarks on what was unclear or missing (e.g. «Druckpreise nicht sichtbar»). Empty when all is clear."
)


def _article_schema() -> dict:
    tier = build_strict_object({"from_quantity": {"type": "number"}, "price": {"type": "number"}})
    cost = build_strict_object(
        {
            "label": {"type": "string"},
            "price": {"type": "number"},
            "per_piece": {"type": "boolean"},
            "from_quantity": {"type": "number"},
            "per_carton": {"type": "boolean"},
            "discountable": {"type": "boolean"},
            "optional": {"type": "boolean"},
            "counted": {"type": "boolean"},
            "shared": {"type": "boolean"},
        }
    )
    article = build_strict_object(
        {
            "supplier_name": {"type": "string"},
            "article_number": {"type": "string"},
            "name": {"type": "string"},
            "description_lines": {"type": "array", "items": {"type": "string"}},
            "colours": {"type": "array", "items": {"type": "string"}},
            "finishing_text": {"type": "string"},
            "currency": {"type": "string", "enum": ["CHF", "EUR", "USD", "GBP"]},
            "price_tiers": {"type": "array", "items": tier},
            "costs": {"type": "array", "items": cost},
            "min_quantity": {"type": ["number", "null"]},
            "discount_percent": {"type": "number"},
            "calculator_quantity": {"type": ["number", "null"]},
            "calculator_total": {"type": ["number", "null"]},
            "pieces_per_carton": {"type": ["number", "null"]},
            "carton_length_cm": {"type": ["number", "null"]},
            "carton_width_cm": {"type": ["number", "null"]},
            "carton_height_cm": {"type": ["number", "null"]},
            "carton_weight_kg": {"type": ["number", "null"]},
            "piece_weight_kg": {"type": ["number", "null"]},
            "delivery_time": {"type": "string"},
            "food": {"type": "boolean"},
            "customs_tariff": {"type": "string"},
            "notes": {"type": "string"},
        }
    )
    return build_strict_object({"articles": {"type": "array", "items": article}})


@dataclass
class UploadedFile:
    file_name: str
    content_type: str
    data: bytes


@dataclass
class SupplierPrice:
    price: float | None
    components: list[CalculatedComponent]
    note: str


class SupplierArticleController:
    """Reads supplier articles that are neither in the online shop nor in a price list, and prices them as the ERP's P-Konfig does:
    every component (article, print per piece, one-off costs spread over the quantity) is EK × exchange rate × supplier factor (LF).
    The model may read purchase prices here (Tim's exception for supplier offers and screenshots, 30.11.2026); they never go into the
    catalogue, the PDF or the reply mail."""

    def __init__(
        self,
        llm: LLM,
        extraction_database: ExtractionDatabase,
        requests_folder: Path,
        files_folder: Path,
        factors_file: Path,
        document_readers: dict[DocumentType, DocumentReader],
        # CHF per unit of a currency (the rates bb's CFO sets, kept in the online shop configuration).
        exchange_rates: Callable[[], dict[str, float]],
        # bb's supplier list: name and the currency bb buys in, per supplier number.
        supplier_directory: SupplierDirectory | None = None,
        # bb's Grundrabatt per supplier (enventa export, local): taken off the article price read from a supplier's page.
        supplier_discounts: SupplierDiscounts | None = None,
        # The fields of every handling row in a currency (see pricing.handling_rule); None: the supplier's factor.
        handling_rule: Callable[[str], dict | None] = lambda currency: None,
    ):
        self.llm = llm
        self.extraction_database = extraction_database
        self.requests_folder = requests_folder
        self.files_folder = files_folder
        self.factors_file = factors_file
        self.document_readers = document_readers
        self.exchange_rates = exchange_rates
        self.supplier_directory = supplier_directory
        self.supplier_discounts = supplier_discounts
        self.handling_rule = handling_rule

    def get_factors(self) -> SupplierFactors:
        if not self.factors_file.is_file():
            self.factors_file.parent.mkdir(parents=True, exist_ok=True)
            self.factors_file.write_text(json.dumps(SupplierFactors().model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")
        return SupplierFactors.model_validate_json(self.factors_file.read_text(encoding="utf-8"))

    def exchange_rate(self, currency: str) -> float | None:
        code = currency.strip().upper() or CHF
        return 1.0 if code == CHF else self.exchange_rates().get(code)

    def price(self, article: SupplierArticleData, quantity: float, source_label: str) -> SupplierPrice:
        rate = self.exchange_rate(article.currency)
        factors = self.get_factors()
        factor = factors.factor_for(article)
        if rate is None:
            return SupplierPrice(None, [], f"Kein Wechselkurs für {article.currency}, Preis bitte von Hand setzen")
        if not article.price_tiers:
            return SupplierPrice(None, [], "Kein Einkaufspreis gelesen, Preis bitte von Hand setzen")
        if factor is None:
            return SupplierPrice(None, [], "Kein Lieferantenfaktor (LF) hinterlegt, Preis bitte von Hand setzen")
        base_discount = self._base_discount(article, source_label)
        components = calculate_components(
            self._components(article, quantity, rate, factor, source_label, base_discount, self.handling_rule(article.currency)), quantity
        )
        price = sales_price(components)
        provisional = " (vorläufig)" if factors.provisional and not _has_own_factor(factors, article) else ""
        currency = article.currency.upper()
        rate_text = "" if currency == CHF else f" × Kurs {rate:g}"
        supplier = article.supplier_name or article.supplier_number or "Lieferant"
        discount = f" − {article.discount_percent:g} % Rabatt" if article.discount_percent else ""
        if base_discount:
            discount = f" − {base_discount:g} % Grundrabatt auf den Artikel"
        note = f"{source_label}: {supplier}, EK {currency}{discount}{rate_text} × LF {factor:g}{provisional}"
        left_out = [cost for cost in article.costs if not cost.counted and cost.label.strip()]
        options = list(dict.fromkeys(cost.label.strip() for cost in left_out if not cost.shared))
        shared = list(dict.fromkeys(cost.label.strip() for cost in left_out if cost.shared))
        if options:
            note += f". Nicht eingerechnet (Option): {', '.join(options)}"
        if shared:
            note += f". Schon beim ersten Artikel der Offerte eingerechnet: {', '.join(shared)}"
        return SupplierPrice(price, components, note)

    # The prices as the document shows them, before discount, rate and factors: each cost with its amount, their sum and the document's own
    # total next to each other.
    def source_check(self, article: SupplierArticleData, quantity: float) -> SourceCheck | None:
        if not article.price_tiers:
            return None
        shown = article.calculator_quantity or quantity
        price = _reached(article.price_tiers, shown).price
        rows = [SourceCheckRow(label=article.name or "Artikel", price_per_piece=price, amount=round(price * shown, 2))]
        per_piece: dict[str, list[SupplierPriceTier]] = {}
        for cost in article.costs:
            if cost.counted and cost.per_piece and not cost.per_carton:
                tier = SupplierPriceTier(from_quantity=cost.from_quantity, price=cost.price)
                per_piece.setdefault(cost.label.strip() or "Veredelung", []).append(tier)
        for label, tiers in per_piece.items():
            price = _reached(tiers, shown).price
            rows.append(SourceCheckRow(label=label, price_per_piece=price, amount=round(price * shown, 2), handling=_is_handling(label)))
        for cost in article.costs:
            if not cost.counted or (cost.per_piece and not cost.per_carton):
                continue
            cartons = math.ceil(shown / article.pieces_per_carton) if cost.per_carton and article.pieces_per_carton else 1
            label = cost.label.strip() or "Einmalkosten"
            rows.append(SourceCheckRow(label=label, amount=round(cost.price * cartons, 2), handling=_is_handling(label)))
        total = round(sum(row.amount for row in rows), 2)
        # Prices per piece worked out from a calculator's amounts are rounded; the difference grows with the quantity.
        tolerance = max(0.05, shown * 0.005)
        document_total = article.calculator_total
        return SourceCheck(
            currency=article.currency.upper(),
            quantity=shown,
            rows=rows,
            total=total,
            document_total=document_total,
            matches=abs(total - document_total) <= tolerance if document_total is not None else None,
            other_quantity=bool(article.calculator_quantity) and article.calculator_quantity != quantity,
            url=article.url,
            files=article.source_files,
        )

    # What sales has to look at for the prices of the document, shown under «Zu prüfen».
    def source_hints(self, article: SupplierArticleData, quantity: float) -> list[str]:
        check = self.source_check(article, quantity)
        if check is None:
            return []
        hints = []
        if check.other_quantity:
            hints.append(
                f"Preise und Handling stammen aus dem Rechner des Lieferanten für {check.quantity:g} Stk., offeriert sind {quantity:g} "
                f"Stk. Bitte einen Screenshot mit {quantity:g} Stk. einlesen."
            )
        if check.matches is False and check.document_total is not None:
            hints.append(
                f"Die gelesenen Preise geben {check.currency} {check.total:.2f}, im Beleg steht {check.currency} "
                f"{check.document_total:.2f}. Bitte in der P-Konfig unter «Mit Beleg vergleichen» prüfen."
            )
        return hints

    # A stored screenshot or offer of the run, or the attachment of the run's mails it was read from.
    async def source_file(self, extraction_id: str, file_name: str) -> UploadedFile:
        path = self.files_folder / safe_file_name(extraction_id) / PurePath(file_name).name
        if path.is_file():
            return UploadedFile(file_name=path.name, content_type=mimetypes.guess_type(path.name)[0] or "", data=path.read_bytes())
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        for mail in extraction.mails:
            for attachment in mail.attachments:
                if attachment.file_name == file_name:
                    return await self._attachment(extraction_id, attachment.id)
        raise NotFoundError("Beleg", file_name)

    # A supplier's page shows list prices: without a discount named on the page, the supplier's Grundrabatt comes off the article
    # price only; print, setup and other costs stay net (Tim, 09.12.2026). A supplier's offer to bb keeps its prices as they are.
    def _base_discount(self, article: SupplierArticleData, source_label: str) -> float:
        if source_label != SOURCE_URL or article.discount_percent or self.supplier_discounts is None:
            return 0.0
        return self.supplier_discounts.for_supplier(article.supplier_number) or 0.0

    def _components(
        self,
        article: SupplierArticleData,
        quantity: float,
        rate: float,
        factor: float,
        source_label: str,
        base_discount: float = 0.0,
        handling_rule: dict | None = None,
    ) -> list[CalculationComponent]:
        factors = {EXCHANGE_RATE_LABEL: rate, SUPPLIER_FACTOR_LABEL: factor}
        common = {
            "supplier": article.supplier_number,
            "supplier_name": article.supplier_name,
            "purchase_currency": article.currency.upper(),
            "exchange_rate": rate,
            "source": source_label,
            "factors": factors,
        }

        # A price as the offer shows it, less the offer's reseller discount: the P-Konfig shows the list price and the discount.
        def _priced(
            position: int, label: str, group: ComponentGroup, price: float, discount: float, flat: bool = False, suffix: str = ""
        ) -> CalculationComponent:
            net = round(price * (1 - discount / 100), 4)
            # Handling rows have a factor and a sales rate of their own where the rule is set.
            own = {}
            if suffix == HANDLING_SUFFIX and handling_rule is not None:
                own = {**handling_rule, "factors": {**factors, **handling_rule["factors"]}}
            return CalculationComponent(
                position=position,
                reference=article.reference + suffix,
                label=label,
                group=group,
                list_price=price if discount else None,
                supplier_discount_percent=discount,
                purchase_price=net,
                purchase_price_in_currency=net,
                flat=flat,
                **(common | own),
            )

        tier = _reached(article.price_tiers, quantity)
        article_discount = article.discount_percent or base_discount
        components = [_priced(ARTICLE_POSITION, article.name or "Artikel", ComponentGroup.ARTICLE, tier.price, article_discount)]
        # Options the customer did not ask for and shared costs counted with another article stay out of the price.
        costs = [cost for cost in article.costs if cost.counted]
        per_piece: dict[str, list[SupplierCost]] = {}
        for cost in costs:
            if cost.per_piece and not cost.per_carton:
                per_piece.setdefault(cost.label.strip() or "Veredelung", []).append(cost)
        position = ARTICLE_POSITION
        for label, tiers in per_piece.items():
            reached = _reached([SupplierPriceTier(from_quantity=cost.from_quantity, price=cost.price) for cost in tiers], quantity)
            discount = article.discount_percent if all(cost.discountable for cost in tiers) else 0.0
            position += 10
            if _is_transport(label) or _is_handling(label):
                # Freight per piece is transport, a flat row for the whole quantity as the P-Konfig's «Transport vom Lieferanten»;
                # handling per piece likewise one row for the whole quantity, as the handling article.
                amount = reached.price * quantity
                text = f"{label} ({quantity:g} × {reached.price:g})"
                group, suffix = (
                    (ComponentGroup.TRANSPORT, TRANSPORT_SUFFIX) if _is_transport(label) else (ComponentGroup.ANCILLARY, HANDLING_SUFFIX)
                )
                components.append(_priced(position, text, group, amount, discount, flat=True, suffix=suffix))
                continue
            components.append(_priced(position, label, ComponentGroup.FINISHING, reached.price, discount, suffix=FINISHING_SUFFIX))
        for cost in costs:
            if cost.per_piece and not cost.per_carton:
                continue
            label = cost.label.strip() or "Einmalkosten"
            amount = cost.price
            if cost.per_carton:
                # A flat amount for all cartons of the order, as the P-Konfig's Pauschal rows: cartons × price per carton.
                cartons = math.ceil(quantity / article.pieces_per_carton) if article.pieces_per_carton else 1
                amount = cost.price * cartons
                label = f"{label} ({cartons} × {cost.price:g})"
            position += 10
            discount = article.discount_percent if cost.discountable else 0.0
            # The ERP article follows from the kind (bb's guide): transport as transport, handling as the handling article, other
            # one-off costs as the step articles of the ancillary costs (setup, cliché, film ...), costs per carton as packing work.
            if cost.per_carton:
                group, suffix = ComponentGroup.ANCILLARY, CARTON_SUFFIX
            elif _is_transport(label):
                group, suffix = ComponentGroup.TRANSPORT, TRANSPORT_SUFFIX
            elif _is_handling(label):
                group, suffix = ComponentGroup.ANCILLARY, HANDLING_SUFFIX
            else:
                group, suffix = ComponentGroup.ANCILLARY, SETUP_SUFFIX
            components.append(_priced(position, label, group, amount, discount, flat=True, suffix=suffix))
        return components

    # Source «URL mit Screenshot»: the page gives the article data, the screenshots its prices (they need the supplier login).
    async def read_from_url(
        self, extraction_id: str, url: str, supplier_number: str, images: list[UploadedFile]
    ) -> SupplierArticleReadResult:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        warnings: list[str] = []
        page_text, page_warning = await asyncio.to_thread(_page_text, url.strip()) if url.strip() else ("", None)
        if page_warning:
            warnings.append(page_warning)
        pictures = [image for image in images if _image_type(image) is not None][:MAX_IMAGES]
        if len(pictures) < len(images):
            warnings.append("Nur Bilder (PNG, JPG, WebP, GIF) werden gelesen, höchstens 8")
        if not page_text and not pictures:
            warnings.append("Weder Seite noch Screenshots lesbar")
            return SupplierArticleReadResult(articles=[], warnings=warnings)
        stored = [self._store(extraction_id, image) for image in pictures]
        content = f"Product page: {url.strip() or '(none)'}\n\n<page>\n{page_text or '(not readable)'}\n</page>\n\n"
        content += f"{len(pictures)} screenshot(s) of the prices follow." if pictures else "No screenshots."
        content += self._currency_hint(supplier_number) + _request_hint(extraction.message)
        message = LLMMessage(role=LLMRole.USER, content=content, images=[_data_url(image) for image in pictures])
        articles = await self._ask_model(message)
        for article in articles:
            article.url = url.strip()
            article.supplier_number = supplier_number.strip()
            article.source_files = stored
        warnings += self._check_supplier(supplier_number, articles)
        if not articles:
            warnings.append("Kein Artikel erkannt")
        return SupplierArticleReadResult(articles=articles, warnings=warnings)

    # Source «Lieferantenofferte»: an attachment of the run's mails or an uploaded file (PDF, Excel, Word, text or a picture).
    async def read_from_offer(
        self, extraction_id: str, supplier_number: str, attachment_id: str | None, upload: UploadedFile | None
    ) -> SupplierArticleReadResult:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        if upload is not None:
            file = upload
            stored = [self._store(extraction_id, upload)]
        elif attachment_id:
            file = await self._attachment(extraction_id, attachment_id)
            stored = [file.file_name]
        else:
            return SupplierArticleReadResult(articles=[], warnings=["Keine Datei gewählt"])
        warnings: list[str] = []
        hint = self._currency_hint(supplier_number) + _request_hint(extraction.message)
        if _image_type(file) is not None:
            message = LLMMessage(role=LLMRole.USER, content=f"A supplier's offer as a picture follows.{hint}", images=[_data_url(file)])
        else:
            # The supplier's mail itself (.msg from Outlook or .eml): its text and the text of its attachments (Tim, 07.12.2026).
            if PurePath(file.file_name).suffix.lower() in MAIL_EXTENSIONS:
                text = await asyncio.to_thread(self._mail_text, file)
            else:
                text = await asyncio.to_thread(read_attachment_text, file.file_name, file.data, self.document_readers)
            if not text:
                return SupplierArticleReadResult(articles=[], warnings=[f"«{file.file_name}» ist nicht lesbar (kein Text gefunden)"])
            if len(text) > MAX_OFFER_CHARS:
                warnings.append("Offerte sehr lang, nur der Anfang wurde gelesen")
            message = LLMMessage(
                role=LLMRole.USER, content=f"Supplier offer «{file.file_name}»:\n\n<offer>\n{text[:MAX_OFFER_CHARS]}\n</offer>{hint}"
            )
        articles = await self._ask_model(message)
        for article in articles:
            article.supplier_number = supplier_number.strip()
            article.source_files = stored
        _count_shared_once(articles)
        warnings += self._check_supplier(supplier_number, articles)
        if not articles:
            warnings.append("Kein Artikel erkannt")
        return SupplierArticleReadResult(articles=articles, warnings=warnings)

    # The text of a supplier's mail and of its attachments, each under its file name; signature pictures are left out.
    def _mail_text(self, file: UploadedFile) -> str:
        try:
            mail = read_mail(file.file_name, file.data)
        except MailReadError as e:
            logger.info(f"Supplier mail {file.file_name} not readable: {e}")
            return ""
        parts = [f"Mail «{mail.subject}» from {mail.sender_name or mail.sender_email}:\n{mail.body.strip()}"]
        for attachment in mail.attachments:
            if attachment.inline or is_image(attachment.file_name):
                continue
            text = read_attachment_text(attachment.file_name, attachment.data, self.document_readers)
            if text:
                parts.append(f"Attachment «{attachment.file_name}»:\n{text.strip()}")
        return "\n\n".join(parts)

    # The currency bb buys in from the supplier, as a hint for the model when the document does not say it clearly.
    def _currency_hint(self, supplier_number: str) -> str:
        supplier = self.supplier_directory.find(supplier_number) if self.supplier_directory is not None else None
        if supplier is None or supplier.currency is None:
            return ""
        return f"\n\nbb buys from this supplier ({supplier.name}) in {supplier.currency}; use it when the document shows no currency."

    # Fills in the supplier's name from bb's list and names a currency that differs from the one bb buys in (Tim, 01.12.2026: the
    # currency of the EK follows the supplier). The price stays in the currency of the document; sales decides.
    def _check_supplier(self, supplier_number: str, articles: list[SupplierArticleData]) -> list[str]:
        number = supplier_number.strip()
        if not number or self.supplier_directory is None:
            return []
        supplier = self.supplier_directory.find(number)
        if supplier is None:
            return [f"Lieferant {number} steht nicht in der Lieferantenliste, bitte Nummer prüfen"]
        warnings = []
        if supplier.currency is None:
            warnings.append(
                f"Lieferant {number} ({supplier.name}) hat in der Lieferantenliste den Währungscode {supplier.currency_code}, der keiner Währung zugeordnet ist"
            )
        for article in articles:
            article.supplier_name = supplier.name
            if supplier.currency is not None and article.currency.upper() != supplier.currency:
                warnings.append(
                    f"{article.name}: Preise in {article.currency.upper()}, bb kauft bei {supplier.name} laut Lieferantenliste in "
                    f"{supplier.currency}. Bitte Währung prüfen."
                )
        return warnings

    async def _ask_model(self, message: LLMMessage) -> list[SupplierArticleData]:
        result = await self.llm.generate_json(
            messages=[LLMMessage(role=LLMRole.SYSTEM, content=READ_SYSTEM_PROMPT), message],
            json_schema=_article_schema(),
            schema_name="supplier_articles",
        )
        articles = []
        for raw in result.get("articles", []):
            try:
                articles.append(SupplierArticleData.model_validate(raw))
            except ValueError as e:
                logger.warning(f"A supplier article the model returned is not valid: {e}")
        return articles

    async def _attachment(self, extraction_id: str, attachment_id: str) -> UploadedFile:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        for mail in extraction.mails:
            for attachment in mail.attachments:
                if attachment.id == attachment_id:
                    data = (self.requests_folder / mail.id / attachment.stored_name).read_bytes()
                    return UploadedFile(file_name=attachment.file_name, content_type=attachment.content_type, data=data)
        raise NotFoundError("Attachment", attachment_id)

    def _store(self, extraction_id: str, file: UploadedFile) -> str:
        folder = self.files_folder / safe_file_name(extraction_id)
        folder.mkdir(parents=True, exist_ok=True)
        name = f"{datetime.now():%Y%m%d-%H%M%S}_{safe_file_name(file.file_name)}"
        (folder / name).write_bytes(file.data)
        return name


TRANSPORT_WORDS = ("fracht", "transport", "versand", "porto", "lieferkosten", "shipping", "freight", "delivery")
# Work on cartons and labels is packing, also for the shipping carton («Etiketten Versandkarton»).
PACKING_WORDS = ("karton", "etikett", "label", "carton")


def _is_transport(label: str) -> bool:
    text = label.casefold()
    return any(word in text for word in TRANSPORT_WORDS) and not any(word in text for word in PACKING_WORDS)


# Handling is always the P-Konfig's handling article, never a step article of the one-off costs (Tim, 08.12.2026).
def _is_handling(label: str) -> bool:
    return "handling" in label.casefold()


MAX_REQUEST_CHARS = 4_000


# The customer's request, so the model can tell which options of the offer the customer asked for.
def _request_hint(message: str) -> str:
    text = (message or "").strip()
    if not text:
        return ""
    return f"\n\nThe customer's request:\n<request>\n{text[:MAX_REQUEST_CHARS]}\n</request>"


# A one-off cost the offer names once for several articles (the same label and price on each) counts in the first article only;
# on the others it stays visible as «not counted».
def _count_shared_once(articles: list[SupplierArticleData]) -> None:
    seen: set[tuple[str, float]] = set()
    for article in articles:
        for cost in article.costs:
            if not cost.shared or cost.per_piece or not cost.counted:
                continue
            key = (cost.label.strip().casefold(), round(cost.price, 4))
            if key in seen:
                cost.counted = False
            else:
                seen.add(key)


def _reached(tiers: list[SupplierPriceTier], quantity: float) -> SupplierPriceTier:
    ordered = sorted(tiers, key=lambda tier: tier.from_quantity)
    reached = [tier for tier in ordered if quantity >= tier.from_quantity]
    return reached[-1] if reached else ordered[0]


def _has_own_factor(factors: SupplierFactors, article: SupplierArticleData) -> bool:
    keys = {key.strip().casefold() for key in factors.factors}
    return any(key.strip() and key.strip().casefold() in keys for key in (article.supplier_number, article.supplier_name))


def _image_type(file: UploadedFile) -> str | None:
    if file.content_type.startswith("image/") and file.content_type in IMAGE_TYPES.values():
        return file.content_type
    return IMAGE_TYPES.get(PurePath(file.file_name).suffix.lower())


def _data_url(file: UploadedFile) -> str:
    return f"data:{_image_type(file)};base64,{base64.b64encode(file.data).decode('ascii')}"


# The visible text of a product page; supplier pages that need a login or JavaScript give little, the screenshots carry the prices.
def _page_text(url: str) -> tuple[str, str | None]:
    if not url.lower().startswith(("http://", "https://")):
        return "", "Die URL muss mit http:// oder https:// beginnen"
    if not is_public_url(url):
        logger.info(f"Supplier page {url} skipped: not a public address")
        return "", "Adresse nicht öffentlich erreichbar, nur die Screenshots werden verwendet"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "de-CH,de;q=0.9"})
    try:
        with open_public_url(request, timeout=PAGE_TIMEOUT_SECONDS) as response:
            charset = response.headers.get_content_charset() or "utf-8"
            raw = read_limited(response, 3_000_000).decode(charset, errors="replace")
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, LookupError, ValueError) as e:
        logger.info(f"Supplier page {url} not readable: {e}")
        return "", "Seite nicht lesbar, nur die Screenshots werden verwendet"
    text = tame_text(html.unescape(drop_tags(drop_elements(raw, ("script", "style", "noscript", "svg"), " "), "\n")))
    lines = [_SPACE.sub(" ", line).strip() for line in text.splitlines()]
    text = _BLANK_LINES.sub("\n", "\n".join(line for line in lines if line)).strip()
    return text[:MAX_PAGE_CHARS], None if text else "Seite ohne lesbaren Text, nur die Screenshots werden verwendet"
