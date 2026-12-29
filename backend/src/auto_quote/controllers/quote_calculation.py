from collections.abc import Callable
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from pathlib import Path

from pydantic import BaseModel

from auto_quote.controllers.onlineshop import OnlineshopController
from auto_quote.controllers.price_list import PriceListController
from auto_quote.controllers.supplier_article import SOURCE_OFFER, SOURCE_URL, SupplierArticleController
from auto_quote.errors import MissingQuoteError
from auto_quote.extensions import Extensions, PositionContext
from auto_quote.models.extraction import Extraction, ExtractionDatabase, get_current_draft, get_latest_quote
from auto_quote.models.quote import QuoteLine
from auto_quote.models.quote_calculation import (
    CARTON_SUFFIX,
    FINISHING_SUFFIX,
    HANDLING_SUFFIX,
    SETUP_SUFFIX,
    TRANSPORT_SUFFIX,
    CalculatedComponent,
    CalculationComponent,
    ComponentGroup,
    LineCalculation,
    QuoteCalculation,
    QuoteCalculationData,
)
from auto_quote.models.quote_configuration import MarginStep
from auto_quote.models.quote_draft import DraftPosition, PkonfigArticles, PkonfigAutomatic, PositionSource, SetupArticleRule
from auto_quote.onlineshop.models import PrintTechnique
from auto_quote.price_lists.calculation import (
    CENT,
    HUNDRED,
    SUPPLIER_FACTOR_LABEL,
    apply_component_edits,
    calculate_component,
    calculate_components,
    decimal,
    round_cent,
)
from auto_quote.utils.offer_text import tier_groups
from auto_quote.utils.request_checks import money, names_article


# Source shown in the P-Konfig for components copied from the ERP's product configurator into the calculation file.
ERP_SOURCE = "ERP-Kalkulation"
# Every position has a P-Konfig (Tim, 03.12.2026), also one without a calculation (e.g. ancillary costs, postage, a free line): it gets
# a row of its own with the price it has; its cost is unknown until the salesperson enters the EK in that row.
OWN_ROW_SOURCE = "Offertzeile"
OWN_ROW_NOTE = "Keine Kalkulation hinterlegt: EK in dieser Zeile erfassen"
# A closing line (ancillary costs included, postage) costs nothing itself: its row has EK 0, as in the ERP (Tim, 08.12.2026).
CLOSING_ROW_NOTE = "Schlusszeile ohne eigene Kosten"
OWN_ROW_KEY = f"{ComponentGroup.ARTICLE}|own"
AUTOMATIC_SOURCE = "P-Konfig"
UNREGISTERED_SUPPLIER_NOTE = "Lieferant{name} nicht im ERP erfasst, Mailadresse notieren"
AUTOMATIC_POSITION = 900
ARTICLE_PLACEHOLDER = "{article}"
# Endings of the rows the online shop and the price lists give a finishing's one-off costs and handling (e.g. "<technique>_setup").
ABOVE_STEPS_NOTE = "Über der höchsten Stufe: Artikel «inklusive» mit dem Betrag, bitte prüfen"
ABOVE_STEPS_WARNING = "Nebenkosten über der höchsten Stufe: EK als VP übernommen, bitte prüfen"
# The ERP takes article numbers of up to 30 characters. A technique's code of up to 25 is its number there, a longer one goes by its
# short name from the export (Tim, 24.12.2026); both get the ending of the P-Konfig.
ERP_NUMBER_LENGTH = 30
ERP_CODE_LENGTH = 25
ERP_NUMBER_ENDING = "_P"
LONG_NUMBER_NOTE = "Artikelnummer mit «{ending}» {length} Zeichen lang, das ERP erlaubt {limit}: kurze Nummer im PIM eintragen"
ANCILLARY_LABEL = "Nebenkosten"
# Margen-Obergrenze (Tim, 08.12.2026): it applies to articles entered new, from a URL or a supplier offer, only.
MARGIN_CAP_SOURCES = (PositionSource.URL, PositionSource.SUPPLIER_OFFER)
# Newly entered articles get an Importquote of their own (the shop's articles have theirs from the PIM).
IMPORT_QUOTA_SOURCES = (PositionSource.CATALOGUE, PositionSource.URL, PositionSource.SUPPLIER_OFFER)
IMPORT_QUOTA_LABEL = "IQ"
# Between the note of purchasing and the lines of the extensions in the Memo field: two empty lines.
MEMO_SEPARATOR = "\n\n\n"
# A higher quantity of a price tier should not cost more per piece (Tim, 23.12.2026); it is a point of «Zu prüfen».
# The price the customer names, of another supplier or as a target (Tim, 28.12.2026): what would remain at that price.
TARGET_PRICE_FIELD_KEYS = ("zielpreis",)
QUANTITY_FIELD_KEYS = ("menge", "quantity")
TARGET_PRICE = "Der Kunde nennt {price} pro Stück (Preis eines anderen Anbieters oder Zielpreis), offeriert sind CHF {quoted:.2f}."
TARGET_MARGIN = " Bei seinem Preis bliebe eine Marge von {margin:.1f} % (CHF {amount:.2f} pro Stück)."
TARGET_LOSS = " Bei seinem Preis wäre es ein Verlust von CHF {amount:.2f} pro Stück (EK CHF {cost:.2f})."
TIER_PRICE_HINT = "Stückpreis {price:.2f} höher als bei {quantity} Stk. ({lower:.2f}), Staffel prüfen"
MARGIN_CAP_NOTE = "Margen-Obergrenze: LF {before:g} auf {after:g}"
MARGIN_STEP_NOTE = " (Stufe bis CHF {up_to:g}: {percentage:g} %)"
# The lowered LF has two decimals as in enventa (Tim, 09.12.2026), cut down so the margin never goes above the limit.
FACTOR_DECIMALS = Decimal("0.01")


# The one-off costs of a position as a charge of their own (see QuoteCalculationController.ancillary_charge).
class AncillaryCharge(BaseModel):
    reference: str
    label: str
    purchase_price: float
    sales_price: float
    # Above the highest step: the article «included» carries the EK as its price; the salesperson checks it.
    above_steps: bool = False


class QuoteCalculationController:
    """Shows how the price of each quote line is built from purchase prices: purchase price per unit, factors to the gross sales price,
    customer discount, cost price (Einstandspreis) and contribution margin, for the calculated and for the quoted price.

    A line is calculated from the calculation file when it has an entry there (a calculation copied from the ERP), otherwise from the
    online shop (see OnlineshopController) or the supplier price lists (see PriceListController) with the finishing the quote chose."""

    def __init__(
        self,
        extraction_database: ExtractionDatabase,
        data_file: Path,
        price_list_controller: PriceListController | None = None,
        onlineshop_controller: OnlineshopController | None = None,
        supplier_article_controller: SupplierArticleController | None = None,
        pkonfig_articles_file: Path | None = None,
        extensions: Extensions | None = None,
        max_margin_percentage: Callable[[], float | None] | None = None,
        max_margin_steps: Callable[[], list[MarginStep]] | None = None,
        # bb's quote rate of a currency (CHF per unit), for a price the customer names in another one.
        exchange_rate: Callable[[str], float | None] | None = None,
        # The Vorzeigemodus shows no real margin, also not in a hint.
        hides_margins: Callable[[], bool] | None = None,
    ):
        self.extraction_database = extraction_database
        self.data_file = data_file
        self.price_list_controller = price_list_controller
        self.onlineshop_controller = onlineshop_controller
        self.supplier_article_controller = supplier_article_controller
        self.pkonfig_articles_file = pkonfig_articles_file
        # Local extensions (see auto_quote.extensions) may add or fill rows of the P-Konfig.
        self.extensions = extensions or Extensions()
        # The Margen-Obergrenze of the admin (quote configuration), read on every calculation; None or no value: no limit.
        self.max_margin_percentage = max_margin_percentage
        # The Margen-Obergrenze by position value; when set it replaces the single value.
        self.max_margin_steps = max_margin_steps
        self.exchange_rate = exchange_rate
        self.hides_margins = hides_margins

    async def get_quote_calculation(self, extraction_id: str) -> QuoteCalculation:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        quote = get_latest_quote(extraction)
        if quote is None:
            raise MissingQuoteError(f"Extraction {extraction.id} has no quote")
        data = self._read_data()
        # Lines of the draft carry the colour the salesperson chose; it picks the shop variant as it does for the price.
        draft = get_current_draft(extraction)
        positions = list(draft.positions) if draft is not None else []
        lines = []
        for index, line in enumerate(quote.lines):
            position = positions[index] if index < len(positions) else None
            supplier_line = self._supplier_line(line, position) if position is not None else None
            if supplier_line is not None:
                lines.append(supplier_line)
            else:
                lines.append(
                    self._calculate_line(
                        line,
                        data,
                        position.variant_text if position is not None else line.details,
                        position.component_edits if position is not None else [],
                        position is not None and position.ancillary_shown,
                        position,
                    )
                )
        return QuoteCalculation(lines=self._with_target_price(extraction, positions, _with_tier_price_hints(quote.lines, lines)))

    # The hint on the price the customer names, at the article it is for: the only one of the quote, else the one the customer names with
    # it; of several quantities the requested one. The model asks sales when it is not clear which article is meant.
    def _with_target_price(
        self, extraction: Extraction, positions: list[DraftPosition], lines: list[LineCalculation]
    ) -> list[LineCalculation]:
        field = next((field for field in extraction.fields if field.key in TARGET_PRICE_FIELD_KEYS and field.value), None)
        given = money(str(field.value)) if field is not None else None
        if field is None or given is None or len(positions) != len(lines):
            return lines
        articles = [
            index
            for index, position in enumerate(positions)
            if not position.closing and not position.ancillary_for and lines[index].quoted_price > 0
        ]
        names = {index: positions[index].description.strip().split("\n", 1)[0] for index in articles}
        if len({positions[index].product_reference or names[index] for index in articles}) > 1:
            evidence = field.evidence or ""
            articles = [
                index
                for index in articles
                if names_article(evidence, names[index]) or (positions[index].product_reference or "-") in evidence
            ]
            if len({positions[index].product_reference or names[index] for index in articles}) != 1:
                return lines
        if not articles:
            return lines
        wanted = next((str(field.value) for field in extraction.fields if field.key in QUANTITY_FIELD_KEYS), "")
        index = next((index for index in articles if f"{positions[index].quantity:g}" == wanted), articles[0])
        hint = self._target_price_hint(given, lines[index])
        lines = list(lines)
        lines[index] = lines[index].model_copy(update={"checks": [hint, *lines[index].checks]})
        return lines

    def _target_price_hint(self, given: tuple[float, str], line: LineCalculation) -> str:
        amount, currency = given
        shown = f"{currency} {amount:.2f}"
        rate = 1.0 if currency == "CHF" else self.exchange_rate(currency) if self.exchange_rate is not None else None
        price = round_cent(decimal(amount) * decimal(rate)) if rate else None
        if price is not None and currency != "CHF":
            shown += f" (CHF {price:.2f})"
        text = TARGET_PRICE.format(price=shown, quoted=line.quoted_price)
        if price is None or line.cost_price is None or (self.hides_margins is not None and self.hides_margins()):
            return text
        margin = price - decimal(line.cost_price)
        if margin < 0:
            return text + TARGET_LOSS.format(amount=-margin, cost=line.cost_price)
        return text + TARGET_MARGIN.format(margin=_margin_percent(price, decimal(line.cost_price)) or 0, amount=margin)

    # A position from «URL mit Screenshot» or «Lieferantenofferte» is calculated from the supplier article it carries.
    def _supplier_line(self, line: QuoteLine, position: DraftPosition) -> LineCalculation | None:
        labels = {PositionSource.URL: SOURCE_URL, PositionSource.SUPPLIER_OFFER: SOURCE_OFFER}
        if position.supplier_article is None or position.source not in labels or self.supplier_article_controller is None:
            return None
        priced = self.supplier_article_controller.price(position.supplier_article, line.quantity, labels[position.source])
        calculation = self.complete_line(
            line, priced.components, position.component_edits, priced.note, without_ancillary=position.ancillary_shown, position=position
        )
        hints = self.supplier_article_controller.source_hints(position.supplier_article, line.quantity)
        return calculation.model_copy(update={"checks": [*hints, *calculation.checks]}) if hints else calculation

    # The P-Konfig of a line from its calculated rows: the row of its own when it has none, the rows every P-Konfig has (or every
    # food article), then the rows the salesperson changed or added. without_ancillary leaves the one-off costs out: they are shown as
    # a position of their own («Nebenkosten ausweisen»).
    def complete_line(
        self,
        line: QuoteLine,
        components: list[CalculatedComponent],
        edits: list[CalculationComponent],
        note: str = "",
        cost_complete: bool = True,
        without_ancillary: bool = False,
        position: DraftPosition | None = None,
    ) -> LineCalculation:
        settings = self._pkonfig_articles()
        closing = position is not None and position.closing
        # With the colours of an order together, the one-off costs stand in the rows as a share: their article follows the whole cost.
        rows = self._erp_references(list(components), max(line.quantity, line.setup_quantity), settings) or _own_row(line, closing)
        if position is not None and position.source in IMPORT_QUOTA_SOURCES:
            rows = [_with_import_quota(row, settings, line.quantity) for row in rows]
        rows += self._automatic_rows(line, rows, settings, position)
        context = PositionContext(line=line, position=position)
        rows = self.extensions.adjust_rows(context, rows)
        if position is not None and not closing and position.source in MARGIN_CAP_SOURCES:
            rows = self._with_margin_cap(rows, line.quantity)
        # Numbered first: an edit carries the number the P-Konfig shows, so a changed row keeps its place.
        rows = apply_component_edits(_numbered(rows), edits, line.quantity)
        if without_ancillary:
            rows = [row for row in rows if not is_ancillary(row)]
        # The row of its own has no EK until the salesperson enters one: until then the cost and the margin are not known.
        if not closing and any(row.key == OWN_ROW_KEY and not row.edited for row in rows):
            cost_complete = False
        calculation = line_calculation(line, rows, note, cost_complete)
        memo = self._memo(line, context, calculation.components) if not closing else ""
        checks = self.extensions.checks(context, calculation.components) if not closing else []
        if position is not None and position.tier_hint:
            checks = [position.tier_hint, *checks]
        return calculation.model_copy(update={"memo": memo, "checks": checks}) if memo or checks else calculation

    # The Memo field of the P-Konfig (Tim, 14.12.2026): purchasing's P-Konfig note of the article (a shop article's from the export,
    # any other article's from the supplier list), two empty lines, then what the local extensions add (e.g. the CO2 of the calculation).
    def _memo(self, line: QuoteLine, context: PositionContext, rows: list[CalculatedComponent]) -> str:
        parts = [self._purchasing_note(line, context.position, rows), self.extensions.memo(context, rows).strip()]
        return MEMO_SEPARATOR.join(part for part in parts if part)

    def _purchasing_note(self, line: QuoteLine, position: DraftPosition | None, rows: list[CalculatedComponent]) -> str:
        if position is None or position.source == PositionSource.SHOP:
            article = (
                self.onlineshop_controller.article_for(line.product_reference or "") if self.onlineshop_controller is not None else None
            )
            return article.supplier_note.strip() if article is not None else ""
        directory = self.supplier_article_controller.supplier_directory if self.supplier_article_controller is not None else None
        if directory is None:
            return ""
        number = position.supplier_article.supplier_number.strip() if position.supplier_article is not None else ""
        number = number or next((row.supplier.strip() for row in rows if row.group == ComponentGroup.ARTICLE and row.supplier.strip()), "")
        supplier = directory.find(number) if number else None
        return supplier.memo.strip() if supplier is not None else ""

    # Margen-Obergrenze (Tim, 08.12.2026): a new article whose calculated margin is above the limit set in the admin is sold at the
    # limit. The factor LF of its rows goes down by the same share, so the P-Konfig itself gives the price; rows with an LF of 1 or
    # less and rows with a given sales price stay. Rows the salesperson changes in the P-Konfig win over it.
    #
    # With steps by position value (Tim, 11.12.2026) the steps are tried from the lowest value up: a step applies when the position,
    # sold at its limit, is worth no more than the step's value. Above the last step its limit applies.
    def _with_margin_cap(self, rows: list[CalculatedComponent], quantity: float) -> list[CalculatedComponent]:
        steps = sorted(self.max_margin_steps() if self.max_margin_steps is not None else [], key=lambda step: step.up_to)
        if steps:
            capped = rows
            for step in steps:
                capped = _capped(rows, step.percentage, quantity, MARGIN_STEP_NOTE.format(up_to=step.up_to, percentage=step.percentage))
                if _position_value(capped, quantity) <= decimal(step.up_to):
                    break
            return capped
        limit = self.max_margin_percentage() if self.max_margin_percentage is not None else None
        return _capped(rows, limit, quantity)

    def _automatic_rows(
        self, line: QuoteLine, rows: list[CalculatedComponent], settings: PkonfigArticles, position: DraftPosition | None = None
    ) -> list[CalculatedComponent]:
        wanted = [article for article in settings.articles if article.automatic != PkonfigAutomatic.NEVER]
        if not wanted:
            return []
        reference = (line.product_reference or "").strip()
        # Food from the online shop by its category; food from a supplier's offer or page as the model read it.
        supplier_food = position is not None and position.supplier_article is not None and position.supplier_article.food
        is_food = any(article.automatic == PkonfigAutomatic.FOOD for article in wanted) and (
            supplier_food or self._is_food(reference, settings)
        )
        present = {row.reference.removesuffix("_P") for row in rows}
        added = []
        closing = position is not None and position.closing
        for index, article in enumerate(wanted):
            if article.automatic == PkonfigAutomatic.FOOD and not is_food:
                continue
            if closing and article.products_only:
                continue
            article_reference = article.reference.replace(ARTICLE_PLACEHOLDER, reference)
            if article_reference in present:
                continue
            added.append(
                CalculationComponent(
                    position=AUTOMATIC_POSITION + index,
                    reference=article_reference,
                    label=article.label,
                    group=article.group,
                    flat=article.flat,
                    purchase_price=article.purchase_price,
                    factors=dict(article.factors),
                    purchase_currency=article.currency,
                    source=AUTOMATIC_SOURCE,
                    note=article.note,
                )
            )
        return calculate_components(added, line.quantity) if added else []

    # The ERP article numbers of the one-off finishing costs and the handling instead of the online shop's codes, so the P-Konfig names
    # the articles the ERP has; the row keeps its key, so changes the salesperson made to it still apply.
    def _erp_references(self, rows: list[CalculatedComponent], quantity: float, settings: PkonfigArticles) -> list[CalculatedComponent]:
        known = {article.reference for article in settings.articles}
        mapped = []
        for row in rows:
            changes: dict = {}
            if row.reference.endswith(SETUP_SUFFIX) and settings.setup_rules:
                # The article follows the EK, not the sales price the row keeps (Tim, 03.12.2026): a one-off cost is spread over the
                # quantity, so its EK is the cost per piece times the pieces. Without a known EK the sales price decides.
                per_unit = row.cost_price_per_unit or row.gross_price_per_unit
                amount = round_cent(decimal(per_unit) * decimal(quantity if quantity > 0 else 1))
                reference, above = self._step_article(self._setup_rule(row, settings), amount, settings, known)
                changes = {"reference": reference} if reference else {}
                if above:
                    changes["note"] = f"{ABOVE_STEPS_NOTE}; {row.note}".strip("; ")
            elif row.reference.endswith(HANDLING_SUFFIX) and settings.handling_article:
                changes = {"reference": settings.handling_article}
            elif row.group == ComponentGroup.FINISHING and (technique := self._shop_technique(row)) is not None:
                # A shop technique is an ERP article of its own, named with its code or, when that is too long, its short name.
                reference = row.reference if len(row.reference) <= ERP_CODE_LENGTH else technique.erp_article or row.reference
                changes = {"reference": reference}
                if (length := len(reference + ERP_NUMBER_ENDING)) > ERP_NUMBER_LENGTH:
                    text = LONG_NUMBER_NOTE.format(ending=ERP_NUMBER_ENDING, length=length, limit=ERP_NUMBER_LENGTH)
                    changes["note"] = f"{text}; {row.note}".strip("; ")
            elif row.reference.endswith(FINISHING_SUFFIX):
                # The finishing of a supplier article by its kind (engraving, embroidery ...), else the general finishing article.
                article = self._finishing_article(row, settings)
                changes = {"reference": article} if article else {}
            elif row.reference.endswith(TRANSPORT_SUFFIX) and settings.transport_article:
                changes = {"reference": settings.transport_article}
            elif row.reference.endswith(CARTON_SUFFIX) and settings.carton_article:
                changes = {"reference": settings.carton_article}
            placeholder = settings.unregistered_suppliers.get(row.purchase_currency.upper()) if not row.supplier.strip() else None
            if placeholder and row.source != AUTOMATIC_SOURCE:
                # A supplier the ERP does not know: its number by currency; the salesperson notes the supplier's mail address.
                name = f" ({row.supplier_name})" if row.supplier_name.strip() else ""
                changes["supplier"] = placeholder
                changes["note"] = f"{UNREGISTERED_SUPPLIER_NOTE.format(name=name)}; {changes.get('note', row.note)}".strip("; ")
            mapped.append(row.model_copy(update=changes) if changes else row)
        return mapped

    def _finishing_article(self, row: CalculatedComponent, settings: PkonfigArticles) -> str:
        text = row.label.casefold()
        rule = next((rule for rule in settings.finishing_rules if any(word.casefold() in text for word in rule.words)), None)
        return rule.article if rule is not None else settings.finishing_article

    def _shop_technique(self, row: CalculatedComponent) -> PrintTechnique | None:
        return self.onlineshop_controller.get_index().techniques.get(row.reference) if self.onlineshop_controller is not None else None

    # The rule (row of ERP articles) of a one-off cost: by the technique's kind and colours, as costs per colour and per motif (full
    # colour) are different ERP articles (Tim, 03.12.2026), and by the row's text.
    def _setup_rule(self, row: CalculationComponent, settings: PkonfigArticles) -> SetupArticleRule:
        code = (row.key.split("|")[-1] if row.key else row.reference).removesuffix(SETUP_SUFFIX).removesuffix(HANDLING_SUFFIX)
        technique = self.onlineshop_controller.get_index().techniques.get(code) if self.onlineshop_controller is not None else None
        kind = f"{technique.technique} {technique.colours}" if technique is not None else ""
        text = " ".join([code, kind, row.label]).casefold()
        default = _default_rule(settings)
        return next((rule for rule in settings.setup_rules if any(word.casefold() in text for word in rule.words)), default)

    # The steps are the sales prices the quote shows (Tim, 03.12.2026): the amount goes to the next higher step, 0 to «included»; above
    # the highest step the article «included» carries the amount itself, with a note to check it. A row without steps takes its article
    # for other amounts.
    def _step_article(self, rule: SetupArticleRule, amount: Decimal, settings: PkonfigArticles, known: set[str]) -> tuple[str, bool]:
        included = rule.prefix + settings.setup_included_suffix
        steps = sorted(
            (int(suffix), article)
            for article in known
            if article.startswith(rule.prefix)
            and (suffix := article.removeprefix(rule.prefix)).isdigit()
            and suffix != settings.setup_included_suffix
        )
        if amount <= 0 and included in known:
            return included, False
        if steps:
            higher = next((article for value, article in steps if value >= amount), "")
            if higher:
                return higher, False
            if included in known:
                return included, True
        return _other_setup_article(rule, settings, known) or _other_setup_article(_default_rule(settings), settings, known), False

    # «Nebenkosten ausweisen» (Tim, 03.12.2026): the one-off costs of a position as one charge of their own. Its EK is what the suppliers
    # charge, its VP the next higher step of the ERP article row of the costs (above the highest step the EK itself, to be checked).
    def ancillary_charge(self, rows: list[CalculatedComponent], quantity: float) -> AncillaryCharge:
        pieces = decimal(quantity if quantity > 0 else 1)
        purchase = round_cent(sum((decimal(row.cost_price_per_unit) * pieces for row in rows), Decimal(0)))
        settings = self._pkonfig_articles()
        if not settings.setup_rules or not rows:
            return AncillaryCharge(reference="", label=ANCILLARY_LABEL, purchase_price=float(purchase), sales_price=float(purchase))
        main = max(rows, key=lambda row: row.cost_price_per_unit)
        return self.ancillary_step(self._setup_rule(main, settings).prefix, float(purchase))

    # The charge for an EK the salesperson enters, in the article row that starts with prefix.
    def ancillary_step(self, prefix: str, purchase: float) -> AncillaryCharge:
        settings = self._pkonfig_articles()
        labels = {article.reference: article.label for article in settings.articles}
        rule = next((rule for rule in settings.setup_rules if rule.prefix == prefix), None)
        amount = round_cent(decimal(purchase))
        reference, above = self._step_article(rule, amount, settings, set(labels)) if rule is not None else ("", False)
        suffix = reference.removeprefix(prefix)
        sales = Decimal(int(suffix)) if suffix.isdigit() and not above else amount
        return AncillaryCharge(
            reference=reference,
            label=labels.get(reference, ANCILLARY_LABEL),
            purchase_price=float(amount),
            sales_price=float(sales),
            above_steps=above,
        )

    # The «included» article the quote shows for one-off costs that are in the article price (Tim, 04.12.2026): the one of the rule of
    # the costs when that rule has its own, otherwise the one of the rule for all others (also without rows). "" without rules.
    def included_line(self, rows: list[CalculatedComponent]) -> str:
        settings = self._pkonfig_articles()
        if not settings.setup_rules or not settings.setup_included_suffix:
            return ""
        rule = self._setup_rule(max(rows, key=lambda row: row.cost_price_per_unit), settings) if rows else None
        if rule is None or not rule.included_line:
            rule = _default_rule(settings)
        return rule.prefix + settings.setup_included_suffix

    # All «included» articles, to find such a line on the quote.
    def included_lines(self) -> set[str]:
        settings = self._pkonfig_articles()
        if not settings.setup_included_suffix:
            return set()
        return {rule.prefix + settings.setup_included_suffix for rule in settings.setup_rules}

    # The note for the salesperson when the charge of the one-off costs is above the highest step: the article «included» with a price.
    def ancillary_warning(self, calculation: LineCalculation) -> str:
        settings = self._pkonfig_articles()
        for row in calculation.components:
            prefix = self.ancillary_prefix(row.reference)
            if (
                row.key == OWN_ROW_KEY
                and prefix
                and row.reference == prefix + settings.setup_included_suffix
                and row.sales_price_per_unit > 0
            ):
                return ABOVE_STEPS_WARNING
        return ""

    # The prefix of the article row a reference belongs to, e.g. of a charge the salesperson changes; "" when it is in none.
    def ancillary_prefix(self, reference: str) -> str:
        prefixes = [rule.prefix for rule in self._pkonfig_articles().setup_rules if reference.startswith(rule.prefix)]
        return max(prefixes, key=len, default="")

    def _is_food(self, reference: str, settings: PkonfigArticles) -> bool:
        if not reference or not settings.food_categories or self.onlineshop_controller is None:
            return False
        article = self.onlineshop_controller.find_article(reference)
        if article is None:
            return False
        return any(category.startswith(prefix) for category in article.categories for prefix in settings.food_categories)

    # Read on every request like the calculation file, so a changed list shows without restarting the app.
    def _pkonfig_articles(self) -> PkonfigArticles:
        if self.pkonfig_articles_file is None or not self.pkonfig_articles_file.is_file():
            return PkonfigArticles()
        return PkonfigArticles.model_validate_json(self.pkonfig_articles_file.read_text(encoding="utf-8"))

    # One line, e.g. a draft position with the values the P-Konfig tries out; variant_text names the colour (details and colour).
    def calculate_line(
        self,
        line: QuoteLine,
        variant_text: str,
        edits: list[CalculationComponent] | None = None,
        without_ancillary: bool = False,
        position: DraftPosition | None = None,
    ) -> LineCalculation:
        return self._calculate_line(line, self._read_data(), variant_text, edits or [], without_ancillary, position)

    # True when a local extension makes the price of the position follow its P-Konfig (see LocalExtension.follows_rows).
    def follows_extension(self, position: DraftPosition) -> bool:
        return self.extensions.follows_rows(PositionContext(line=position.to_quote_line(), position=position))

    # Read on every request, so a changed calculation file shows without restarting the app.
    def _read_data(self) -> QuoteCalculationData:
        if not self.data_file.is_file():
            return QuoteCalculationData()
        return QuoteCalculationData.model_validate_json(self.data_file.read_text(encoding="utf-8"))

    def _calculate_line(
        self,
        line: QuoteLine,
        data: QuoteCalculationData,
        variant_text: str,
        edits: list[CalculationComponent],
        without_ancillary: bool = False,
        position: DraftPosition | None = None,
    ) -> LineCalculation:
        reference = line.product_reference or ""
        article = data.articles.get(reference)
        components: list[CalculatedComponent] | None = None
        note = ""
        cost_complete = True
        price_hints: list[str] = []
        shop_info = ""
        if article is not None and article.components:
            components = [
                component.model_copy(update={"source": component.source or ERP_SOURCE})
                for component in calculate_components(article.components, line.quantity)
            ]
            note = article.note
        elif (
            reference
            and self.onlineshop_controller is not None
            and (
                shop_calculation := self.onlineshop_controller.calculate(
                    reference, line.quantity, line.finishing, line.finishing_sides, variant_text, line.tier_quantity, line.setup_quantity
                )
            )
            is not None
        ):
            components = shop_calculation.components
            note = shop_calculation.note
            cost_complete = shop_calculation.cost_complete
            price_hints = shop_calculation.price_hints
            shop_info = shop_calculation.shop_info
        elif reference and self.price_list_controller is not None:
            components = self.price_list_controller.calculate(reference, line.quantity, line.finishing, line.finishing_sides)
            note = self.price_list_controller.provisional_note(reference)
        calculation = self.complete_line(line, components or [], edits, note, cost_complete, without_ancillary, position)
        return calculation.model_copy(update={"checks": [*price_hints, *calculation.checks], "shop_info": shop_info})


def _other_setup_article(rule: SetupArticleRule, settings: PkonfigArticles, known: set[str]) -> str:
    article = rule.other or rule.prefix + settings.setup_other_suffix
    return article if article in known else ""


def _default_rule(settings: PkonfigArticles) -> SetupArticleRule:
    return next((rule for rule in settings.setup_rules if not rule.words), settings.setup_rules[-1])


# The one-off costs of a position that «Nebenkosten ausweisen» moves to a position of their own: the rows of the group ancillary costs
# the calculation brings (online shop, price list, supplier article), not the rows the salesperson or the P-Konfig list added.
def is_ancillary(row: CalculationComponent) -> bool:
    return row.group == ComponentGroup.ANCILLARY and not row.manual and row.source != AUTOMATIC_SOURCE


def _scalable(row: CalculatedComponent) -> bool:
    return row.sales_price is None and not row.fixed_price and not row.fixed_factor and row.factors.get(SUPPLIER_FACTOR_LABEL, 0) > 1


# The rows sold at most at the margin limit (see QuoteCalculationController._with_margin_cap); no limit or a margin below it: unchanged.
def _capped(rows: list[CalculatedComponent], limit: float | None, quantity: float, step_note: str = "") -> list[CalculatedComponent]:
    if limit is None or not 0 < limit < 100:
        return rows
    cost = sum((decimal(row.cost_price_per_unit) for row in rows), Decimal(0))
    price = sum((decimal(row.sales_price_per_unit) for row in rows), Decimal(0))
    if cost <= 0 or price <= cost or (price - cost) / price * HUNDRED <= decimal(limit):
        return rows
    scaled_price = sum((decimal(row.sales_price_per_unit) for row in rows if _scalable(row)), Decimal(0))
    target = cost / (1 - decimal(limit) / HUNDRED)
    if scaled_price <= 0 or target <= price - scaled_price:
        return rows
    share = (target - (price - scaled_price)) / scaled_price
    pieces = decimal(quantity) if quantity > 0 else Decimal(1)
    return [_with_factor_share(row, share, pieces, step_note) if _scalable(row) else row for row in rows]


# The Importquote of a newly entered article's row (Tim, 14.12.2026): set by itself, the supplier's where its shop articles share one,
# else the default; a row that has one (e.g. changed in the P-Konfig) keeps it. Like LF it goes into the gross price, as in the ERP.
def _with_import_quota(row: CalculatedComponent, settings: PkonfigArticles, quantity: float) -> CalculatedComponent:
    if row.group != ComponentGroup.ARTICLE or SUPPLIER_FACTOR_LABEL not in row.factors or IMPORT_QUOTA_LABEL in row.factors:
        return row
    quota = settings.import_quotas.get(row.supplier.strip(), settings.default_import_quota)
    component = CalculationComponent(**row.model_dump(include=set(CalculationComponent.model_fields)))
    return calculate_component(component.model_copy(update={"factors": {**row.factors, IMPORT_QUOTA_LABEL: quota}}), decimal(quantity or 1))


# The sales value of a position: the price of all its rows per piece times the quantity.
def _position_value(rows: list[CalculatedComponent], quantity: float) -> Decimal:
    return sum((decimal(row.sales_price_per_unit) for row in rows), Decimal(0)) * decimal(quantity if quantity > 0 else 1)


def _with_factor_share(row: CalculatedComponent, share: Decimal, quantity: Decimal, step_note: str = "") -> CalculatedComponent:
    before = row.factors[SUPPLIER_FACTOR_LABEL]
    after = float((decimal(before) * share).quantize(FACTOR_DECIMALS, rounding=ROUND_DOWN))
    component = CalculationComponent(**row.model_dump(include=set(CalculationComponent.model_fields)))
    note = "; ".join(part for part in (MARGIN_CAP_NOTE.format(before=before, after=after) + step_note, row.note) if part)
    return calculate_component(
        component.model_copy(update={"factors": {**row.factors, SUPPLIER_FACTOR_LABEL: after}, "note": note}), quantity
    )


# The row of its own of a line without a calculation: the line's article with the price the line has, EK still to be entered.
def _own_row(line: QuoteLine, closing: bool = False) -> list[CalculatedComponent]:
    title = next((text.strip() for text in line.description.splitlines() if text.strip()), "")
    row = CalculationComponent(
        position=10,
        reference=(line.product_reference or "").strip(),
        label=title,
        group=ComponentGroup.ARTICLE,
        sales_price=line.unit_price,
        # The price stays when the salesperson enters the EK; only cost and margin follow.
        fixed_price=True,
        source=OWN_ROW_SOURCE,
        note=CLOSING_ROW_NOTE if closing else OWN_ROW_NOTE,
        key=OWN_ROW_KEY,
    )
    return calculate_components([row], line.quantity)


# The calculation of a line from its components: cost price (Einstand), calculated price and contribution margin per unit.
def line_calculation(line: QuoteLine, components: list[CalculatedComponent], note: str = "", cost_complete: bool = True) -> LineCalculation:
    title = next((text.strip() for text in line.description.splitlines() if text.strip()), "")
    components = _numbered(components)
    if not components:
        return LineCalculation(
            product_reference=line.product_reference,
            description=title,
            quantity=line.quantity,
            quoted_price=line.unit_price,
            has_data=False,
        )

    # The rows carry all decimals; only the sums are rounded to the cent (Tim, 03.12.2026).
    cost_price = round_cent(sum((decimal(component.cost_price_per_unit) for component in components), Decimal(0)))
    calculated_price = round_cent(sum((decimal(component.sales_price_per_unit) for component in components), Decimal(0)))
    quoted_price = round_cent(decimal(line.unit_price))
    if not cost_complete:
        # A purchase price in a currency without exchange rate: the sales side is right, the cost price and the margin are not known.
        return LineCalculation(
            product_reference=line.product_reference,
            description=title,
            quantity=line.quantity,
            quoted_price=float(quoted_price),
            has_data=True,
            note=note,
            components=components,
            calculated_price=float(calculated_price),
        )
    return LineCalculation(
        product_reference=line.product_reference,
        description=title,
        quantity=line.quantity,
        quoted_price=float(quoted_price),
        has_data=True,
        note=note,
        components=components,
        cost_price=float(cost_price),
        calculated_price=float(calculated_price),
        calculated_margin=float(calculated_price - cost_price),
        calculated_margin_percent=_margin_percent(calculated_price, cost_price),
        quoted_margin=float(quoted_price - cost_price),
        quoted_margin_percent=_margin_percent(quoted_price, cost_price),
    )


def _margin_percent(price: Decimal, cost_price: Decimal) -> float | None:
    if price == 0:
        return None
    return float(((price - cost_price) / price * HUNDRED).quantize(CENT, rounding=ROUND_HALF_UP))


# Within the quantities of one version, each quantity whose price per piece is above the one of the quantity below gets a hint.
def _with_tier_price_hints(quote_lines: list[QuoteLine], lines: list[LineCalculation]) -> list[LineCalculation]:
    lines = list(lines)
    for group in tier_groups(quote_lines):
        for lower, higher in zip(group, group[1:], strict=False):
            if quote_lines[higher].quantity <= quote_lines[lower].quantity:
                continue
            price, lower_price = lines[higher].quoted_price, lines[lower].quoted_price
            if price > lower_price + 0.005:
                quantity = f"{quote_lines[lower].quantity:,.0f}".replace(",", "'")
                hint = TIER_PRICE_HINT.format(price=price, quantity=quantity, lower=lower_price)
                lines[higher] = lines[higher].model_copy(update={"checks": [*lines[higher].checks, hint]})
    return lines


POSITION_STEP = 10
GROUP_ORDER = [ComponentGroup.ARTICLE, ComponentGroup.FINISHING, ComponentGroup.ANCILLARY, ComponentGroup.CUSTOMS, ComponentGroup.TRANSPORT]


# The positions of the P-Konfig count up in steps of 10 (10, 20, 30, ...) over all its components (Tim, 01.12.2026), group by group.
def _numbered(components: list[CalculatedComponent]) -> list[CalculatedComponent]:
    ordered = sorted(
        components,
        key=lambda component: (
            GROUP_ORDER.index(component.group) if component.group in GROUP_ORDER else len(GROUP_ORDER),
            component.position,
        ),
    )
    return [component.model_copy(update={"position": (index + 1) * POSITION_STEP}) for index, component in enumerate(ordered)]
