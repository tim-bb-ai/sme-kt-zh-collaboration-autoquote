import re

from pydantic import BaseModel, Field

from auto_quote.utils.offer_text import offer_text


# A supplier article that is neither in the online shop nor in a price list: read by the model from the supplier's product page and
# screenshots of its prices (source «URL mit Screenshot»), or from a supplier's offer (PDF, Excel). Its prices are purchase prices (EK)
# in the supplier's currency; they stay on the salesperson's screen and in the ERP handover, never in the PDF, the reply mail or the
# catalogue.


class SupplierPriceTier(BaseModel):
    from_quantity: float = Field(ge=0)
    price: float = Field(ge=0)


class SupplierCost(BaseModel):
    # e.g. «Tampondruck 1-farbig», «Einrichtekosten», «Klischee».
    label: str
    price: float = Field(ge=0)
    # True: per piece (print price); False: once for the order (setup, film, cliché), spread over the quantity.
    per_piece: bool
    # A per-piece cost with tiers is one entry per tier; the tier reached by the quantity counts.
    from_quantity: float = Field(default=0, ge=0)
    # Per carton (e.g. «Etiketten/Handling je Karton»): the number of cartons follows from the article's pieces_per_carton.
    per_carton: bool = False
    # False when the offer excludes the cost from its reseller discount (e.g. freight «nicht rabattierbar»).
    discountable: bool = True
    # The offer names the cost as an option, an alternative or a charge by the hour («optional», «bei Bedarf», «nach Absprache»).
    optional: bool = False
    # Whether the cost goes into the price: an option only when the customer's request asks for it.
    counted: bool = True
    # A one-off cost the offer names once for all its articles together (e.g. one setup line below two articles): it counts in the
    # first of these articles only.
    shared: bool = False


class SupplierArticleData(BaseModel):
    supplier_name: str = ""
    # bb's supplier number in the ERP, typed in by the salesperson; the article number follows from it (see reference).
    supplier_number: str = ""
    article_number: str = ""
    # Short German title, e.g. «Baumwolltasche Bio».
    name: str
    # One attribute per line in bb's format, e.g. «Material: Baumwolle», «Grösse: 38 x 42 cm».
    description_lines: list[str] = []
    colours: list[str] = []
    # The finishing line in bb's form (guide «Veredelung manuell erfassen», Tim 08.12.2026): technique, position, colours, logo, size,
    # e.g. «Veredelung: Tampondruck, auf Vorderseite, 1-farbig Dunkelblau, «Muster AG»-Logo ca. 4 cm breit». Empty without a print.
    finishing_text: str = ""
    url: str = ""
    currency: str = "CHF"
    price_tiers: list[SupplierPriceTier] = []
    costs: list[SupplierCost] = []
    min_quantity: float | None = None
    # A price calculator shows amounts for one quantity and mostly their total: what the prices above were read from.
    calculator_quantity: float | None = None
    calculator_total: float | None = None
    # Reseller discount the offer grants on its prices (e.g. «Wiederverkäuferrabatt 20 %»); the prices above stay as shown.
    discount_percent: float = Field(default=0, ge=0, lt=100)
    # Packing unit, for costs per carton.
    pieces_per_carton: float | None = None
    # Shipping carton as the offer gives it: outer size in cm and gross weight in kg (with pieces_per_carton: volume and weight per piece).
    carton_length_cm: float | None = None
    carton_width_cm: float | None = None
    carton_height_cm: float | None = None
    carton_weight_kg: float | None = None
    # Weight of one piece in kg when the offer gives it.
    piece_weight_kg: float | None = None
    delivery_time: str = ""
    # Food (sweets, snacks, drinks): the P-Konfig then gets the customs row, as for food from the online shop.
    food: bool = False
    # Customs tariff number when the offer gives it, e.g. «1234.5678».
    customs_tariff: str = ""
    # What the model could not read or is unsure about, shown to the salesperson.
    notes: str = ""
    # Files it was read from (screenshots, offer), stored with the run.
    source_files: list[str] = []

    # The ERP number of an article that is not in the ERP yet (Tim, 08.12.2026): supplier number, «_N» and the first four digits in a row
    # of the supplier's article number, e.g. «AB1234» or «AB1234-07» becomes «<supplier>_N1234». Without four such digits the supplier
    # number and the whole article number, as before.
    @property
    def reference(self) -> str:
        number = self.article_number.strip()
        supplier = self.supplier_number.strip()
        if supplier and number:
            digits = re.search(r"\d{4}", number)
            return f"{supplier}_N{digits.group()}" if digits else f"{supplier}_{number}"
        return number or supplier

    # The article text in bb's structure: title, directly below it one attribute per line in the order and spelling of bb's guide
    # (colour, material, size, details, further attributes, packaging), whatever order the offer had.
    def description(self) -> str:
        lines = [line.strip() for line in self.description_lines if line.strip()]
        # The colours offered make the colour line (guide: «Farben:» always in the text) unless the offer's text already has one.
        if self.colours and not any(_attribute_rank(line) == 0 for line in lines):
            lines.append(f"Farben: {', '.join(colour.strip() for colour in self.colours if colour.strip())}")
        lines.sort(key=_attribute_rank)
        return offer_text("\n".join([self.name.strip(), *lines])) if lines else self.name.strip()


# «Mit Beleg vergleichen» (Tim, 21.12.2026): the prices as the supplier's document shows them, for a quick check of the P-Konfig, the
# handling above all.
class SourceCheckRow(BaseModel):
    label: str
    # None for a one-off cost.
    price_per_piece: float | None = None
    amount: float
    handling: bool = False


class SourceCheck(BaseModel):
    currency: str
    # The quantity of the amounts: the calculator's, else the position's.
    quantity: float
    rows: list[SourceCheckRow]
    total: float
    # The total the document shows; None when it shows none.
    document_total: float | None = None
    matches: bool | None = None
    # The calculator was read for another quantity than the position has.
    other_quantity: bool = False
    url: str = ""
    files: list[str] = []


class SupplierArticleReadResult(BaseModel):
    articles: list[SupplierArticleData]
    # e.g. «Seite nicht lesbar, nur Screenshots verwendet».
    warnings: list[str] = []


# Supplier factors (LF) of the ERP: sales price = EK × exchange rate × LF. bb's factors are internal: they live only in the local
# data/lieferantenfaktoren.json (git-ignored), never in the code. Without a factor there, no sales price is calculated.
class SupplierFactors(BaseModel):
    # The factor for suppliers without their own; None: none set.
    default_factor: float | None = None
    # By supplier number or name (compared without case), e.g. {"<supplier number>": <factor>}.
    factors: dict[str, float] = {}
    provisional: bool = True

    def factor_for(self, article: SupplierArticleData) -> float | None:
        by_key = {key.strip().casefold(): value for key, value in self.factors.items()}
        for key in (article.supplier_number, article.supplier_name):
            if key.strip() and key.strip().casefold() in by_key:
                return by_key[key.strip().casefold()]
        return self.default_factor


# The labels of the attribute lines in the order of bb's guide; any other label is «further description» and comes before the packaging.
ATTRIBUTE_ORDER = (("farbe", "farben"), ("material",), ("grösse", "groesse", "masse", "abmessung"))
PACKAGING_LABELS = ("verpackung",)


def _attribute_rank(line: str) -> int:
    label = line.split(":", 1)[0].strip().casefold() if ":" in line else ""
    for rank, labels in enumerate(ATTRIBUTE_ORDER):
        if label in labels:
            return rank
    return len(ATTRIBUTE_ORDER) + (1 if label in PACKAGING_LABELS else 0)
