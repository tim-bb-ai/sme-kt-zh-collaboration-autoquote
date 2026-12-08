import re
from collections.abc import Awaitable, Callable
from pathlib import Path

from auto_quote.controllers.onlineshop import FINISHING_TEXT_PREFIX, OnlineshopController
from auto_quote.controllers.quote import QuoteController
from auto_quote.controllers.quote_calculation import (
    OWN_ROW_KEY,
    AncillaryCharge,
    QuoteCalculationController,
    is_ancillary,
    line_calculation,
)
from auto_quote.controllers.staff_directory import StaffDirectory
from auto_quote.controllers.supplier_article import SOURCE_OFFER, SOURCE_URL, SupplierArticleController
from auto_quote.controllers.translation import TranslationController
from auto_quote.errors import ConflictError, NotFoundError
from auto_quote.mail.addresses import is_own_address
from auto_quote.models.extraction import Extraction, ExtractionDatabase
from auto_quote.models.product import Product
from auto_quote.models.quote import Quote, QuoteLine, QuoteLineType
from auto_quote.models.quote_calculation import CalculatedComponent, CalculationComponent, ComponentGroup, LineCalculation
from auto_quote.models.quote_draft import (
    DraftCustomer,
    DraftPosition,
    DraftPositionInput,
    DraftPositionOrder,
    DraftPositionUpdate,
    ErpHeaderOptions,
    PkonfigArticles,
    PositionConfiguration,
    PositionConfigurationRequest,
    PositionSource,
    QuoteDraft,
    QuoteDraftUpdate,
    ReviewItem,
    ReviewKind,
)
from auto_quote.onlineshop.search import ShopSearchResult
from auto_quote.price_lists.calculation import apply_component_edits
from auto_quote.utils.ids import generate_id
from auto_quote.utils.offer_text import offer_text


NOTE_SHOP = "Onlineshop"
NOTE_PRICE_LIST = "Preisliste"
NOTE_CATALOGUE = "Katalog"
NOTE_UNKNOWN_ARTICLE = "Artikel nicht im Katalog, Preis bitte von Hand setzen"
NOTE_NO_PRICE = "Preis nicht berechenbar, bitte von Hand setzen"
NOTE_FROM_QUOTE = "Aus der Offerte des Modells"
NOTE_FREE_LINE = "Freie Zeile, Preis bitte von Hand setzen"
NOTE_PKONFIG = "P-Konfig angepasst"
# The price follows the P-Konfig because a local extension adds rows to it (see auto_quote.extensions).
NOTE_PKONFIG_PRICE = "Preis aus P-Konfig"
NOTE_ANCILLARY_SHOWN = "Nebenkosten separat ausgewiesen"
NOTE_ANCILLARY = "Nebenkosten der Position darüber"
ANCILLARY_SOURCE = "Nebenkosten ausgewiesen"
ANCILLARY_UNIT = "pauschal"
NOTE_INCLUDED = "Nebenkosten im Artikelpreis enthalten"
# Values of the request that prefill the customer block (keys of the extraction configuration).
COMPANY_FIELD_KEYS = ("firma", "company")
CONTACT_FIELD_KEYS = ("kontakt", "contact")
TITLE_FIELD_KEYS = ("anrede",)
STREET_FIELD_KEYS = ("strasse", "street")
POSTAL_CITY_FIELD_KEYS = ("plz_ort", "postal_city")
EMAIL_FIELD_KEYS = ("email",)
PHONE_FIELD_KEYS = ("telefon", "phone")
# Questions of the customer (e.g. price tiers, delivery time) become a point to answer in the reply.
QUESTION_FIELD_KEYS = ("fragen", "questions")
MAX_SUGGESTIONS = 3
REVIEW_MISSING_PRODUCT = "Kein Shopartikel gefunden für «{description}»"
REVIEW_CUSTOMER_QUESTION = "{question}"
REVIEW_EMPTY_LINE = "Leere Zeile «{description}» ohne Artikel und ohne Preis weggelassen; bitte prüfen, ob sie in die Offerte gehört"
# Free lines the model sometimes makes from a rule or a word of the request instead of an article: an article number alone
# (e.g. «123_ABC_000») or customs, which the calculation adds itself.
_REFERENCE_ONLY = re.compile(r"^\d{3,}_\w+$")
CUSTOMS_WORDS = ("zoll", "verzollung", "einfuhr")
# Short is a name, not a described service («Zoll und Einfuhrabgaben», «Verzollung»).
MAX_EMPTY_LINE_CHARS = 40
SALUTATION_FORMAT = "Guten Tag {title} {last_name}"
# Changing one of these prices the position again.
PRICE_FIELDS = {
    "product_reference",
    "quantity",
    "finishing",
    "finishing_sides",
    "details",
    "color",
    "size",
    "supplier_article",
    "source",
    "component_edits",
}
# Changing one of these asks again whether a DB of 0 or below is meant (DraftPosition.margin_confirmed).
MARGIN_FIELDS = {
    "manual_price",
    "product_reference",
    "quantity",
    "finishing",
    "finishing_sides",
    "supplier_article",
    "source",
    "component_edits",
}
# Sources whose article is a supplier article read by the model (see SupplierArticleController), not a catalogue product.
SUPPLIER_SOURCES = {PositionSource.URL: SOURCE_URL, PositionSource.SUPPLIER_OFFER: SOURCE_OFFER}
# Value of the request that gives the sizes of a textile (key of the extraction configuration).
SIZE_FIELD_KEYS = ("groessen", "sizes")
# Values of the request that give the colour of the article (keys of the extraction configuration).
COLOUR_FIELD_KEYS = ("artikelfarbe", "farbe", "colour")
ARTICLE_NUMBER_FIELD_KEYS = ("artikelnummer", "article_number")
# The colour line; once one colour is chosen the quote names only that colour (Tim, 01.12.2026), with the label the guide uses for one
# colour too («Farben: Weiss»). Drafts made before 08.12.2026 may still have «Farbe:».
COLOUR_LINE_PREFIX = "Farben:"
OLD_CHOSEN_COLOUR_LINE_PREFIX = "Farbe:"


class QuoteDraftController:
    """Keeps the quote draft the salesperson edits in the one-screen view (see QuoteDraft). The draft is made from the latest quote of the
    run the first time it is asked for; from then on every change goes into the draft and the positions are priced by code, not by the
    model. A reset, or an adjustment by the model, makes it again from the latest quote."""

    def __init__(
        self,
        extraction_database: ExtractionDatabase,
        quote_controller: QuoteController,
        # Lines whose reference starts with one of these come last (ancillary costs, postage; see QuoteTemplate.closing_line_prefixes).
        closing_line_prefixes: list[str] | None = None,
        # Gives a new quote number; used when a draft that started without a quote gets its first position.
        number_provider: Callable[[], str] | None = None,
        # Mail domains of the company itself; such a sender is not the customer (see QuoteTemplate.own_mail_domains).
        own_mail_domains: list[str] | None = None,
        # Finds shop articles close to a product the model could not find (see OnlineshopController.search); None gives no suggestions.
        shop_search: Callable[[str, float, int], Awaitable[list[ShopSearchResult]]] | None = None,
        # For the P-Konfig: the calculation of a position and the master data of shop articles; None shows no calculation.
        calculation_controller: QuoteCalculationController | None = None,
        onlineshop_controller: OnlineshopController | None = None,
        # Translates the customer documents when the quote goes out in another language; None leaves the texts German.
        translation_controller: TranslationController | None = None,
        # Prices positions from «URL mit Screenshot» and «Lieferantenofferte»; None leaves them without price.
        supplier_article_controller: SupplierArticleController | None = None,
        # The local lists of the enventa header fields (see ErpHeaderOptions); None or a missing file: no lists, default terms only.
        header_options_file: Path | None = None,
        # bb's staff list: the names for VK and ABW and the short signs the customer list uses for ABW.
        staff_directory: StaffDirectory | None = None,
        # The cost articles of the P-Konfig (see PkonfigArticle); None or a missing file: an empty list.
        pkonfig_articles_file: Path | None = None,
    ):
        self.extraction_database = extraction_database
        self.quote_controller = quote_controller
        self.closing_line_prefixes = [prefix for prefix in closing_line_prefixes or [] if prefix]
        self.number_provider = number_provider
        self.own_mail_domains = own_mail_domains or []
        self.shop_search = shop_search
        self.calculation_controller = calculation_controller
        self.onlineshop_controller = onlineshop_controller
        self.translation_controller = translation_controller
        self.supplier_article_controller = supplier_article_controller
        self.header_options_file = header_options_file
        self.staff_directory = staff_directory
        self.pkonfig_articles_file = pkonfig_articles_file

    def get_pkonfig_articles(self) -> PkonfigArticles:
        if self.pkonfig_articles_file is None or not self.pkonfig_articles_file.is_file():
            return PkonfigArticles()
        return PkonfigArticles.model_validate_json(self.pkonfig_articles_file.read_text(encoding="utf-8"))

    # Read on every call, so a list changed in the file counts at once.
    def get_header_options(self) -> ErpHeaderOptions:
        options = (
            ErpHeaderOptions.model_validate_json(self.header_options_file.read_text(encoding="utf-8"))
            if self.header_options_file is not None and self.header_options_file.is_file()
            else ErpHeaderOptions()
        )
        members = self.staff_directory.members() if self.staff_directory is not None else []

        def names_in(areas: list[str]) -> list[str]:
            wanted = {area.casefold() for area in areas}
            names = sorted({member.name for member in members if member.area.casefold() in wanted}, key=str.casefold)
            return names or options.staff

        codes = {member.code: member.name for member in members if member.code} | options.staff_codes
        return options.model_copy(
            update={
                "sales_reps": names_in(options.sales_rep_areas),
                "handlers": names_in(options.handler_areas),
                "staff_codes": codes,
            }
        )

    # Header fields left empty get the defaults (payment terms 30 days net, the usual delivery texts); shown, saved with the next change.
    def _with_header_defaults(self, draft: QuoteDraft) -> QuoteDraft:
        options = self.get_header_options()
        header = draft.header
        defaults = {
            "delivery_text_1": header.delivery_text_1 or options.default_delivery_text_1,
            "delivery_text_2": header.delivery_text_2 or options.default_delivery_text_2,
            "payment_terms": header.payment_terms or options.default_payment_terms,
            "status": header.status or options.default_status,
            "delivery_terms": header.delivery_terms or options.default_delivery_terms,
        }
        return draft.model_copy(update={"header": header.model_copy(update=defaults)})

    async def get_draft(self, extraction_id: str) -> QuoteDraft:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        if extraction.draft is not None and not extraction.draft.outdated:
            # Drafts stored before the closing flag existed get it here.
            positions = [position.model_copy(update={"closing": self._is_closing(position)}) for position in extraction.draft.positions]
            return self._with_header_defaults(extraction.draft.model_copy(update={"positions": positions}))
        draft = await self._make_draft(extraction)
        if extraction.draft is not None:
            kept = extraction.draft.customer
            customer = draft.customer.model_copy(
                update={"number": kept.number, "email": kept.email or draft.customer.email, "phone": kept.phone}
            )
            kept_items = [item for item in extraction.draft.review_items if item.kind == ReviewKind.NEW_MAIL and not item.resolved]
            draft = draft.model_copy(
                update={
                    "customer": customer,
                    "number": draft.number or extraction.draft.number,
                    "review_items": [*draft.review_items, *kept_items],
                    # A handover to the ERP stays on record when the draft is made again.
                    "erp_handovers": extraction.draft.erp_handovers,
                    # So do the header fields the salesperson set.
                    "header": extraction.draft.header,
                }
            )
        return await self._save(extraction_id, draft)

    # Makes the draft again from the latest quote of the model; customer number, e-mail, phone and the ERP handovers stay.
    async def reset_draft(self, extraction_id: str) -> QuoteDraft:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        if extraction.draft is not None:
            await self.extraction_database.save_draft(extraction_id, extraction.draft.model_copy(update={"outdated": True}))
        return await self.get_draft(extraction_id)

    async def update_draft(self, extraction_id: str, draft_update: QuoteDraftUpdate) -> QuoteDraft:
        draft = await self.get_draft(extraction_id)
        changes = draft_update.model_dump(exclude_none=True, exclude={"customer", "header"})
        if draft_update.customer is not None:
            changes["customer"] = draft.customer.model_copy(update=draft_update.customer.model_dump(exclude_none=True))
        if draft_update.header is not None:
            changes["header"] = draft.header.model_copy(update=draft_update.header.model_dump(exclude_none=True))
        saved = await self._save(extraction_id, draft.model_copy(update=changes), positions_changed=False)
        # Another language: the texts are translated right away, so the PDF preview that follows is quick.
        if self.translation_controller is not None and draft_update.language is not None and draft_update.language != draft.language:
            await self.translation_controller.translate_draft(extraction_id)
            return await self.get_draft(extraction_id)
        return saved

    async def add_position(self, extraction_id: str, position_input: DraftPositionInput) -> QuoteDraft:
        draft = await self.get_draft(extraction_id)
        values = position_input.model_dump(exclude={"source", "index", "review_item_id"})
        article = position_input.supplier_article
        if article is not None and not position_input.description.strip():
            # A supplier article brings its text in bb's structure (title, then one attribute per line).
            values["description"] = article.description()
        if article is not None:
            values["details"] = _with_finishing_text(position_input.details, article.finishing_text, replace=False)
        position = DraftPosition(id=generate_id(), source=position_input.source, type=QuoteLineType.EXTRA, **values)
        description_given = bool(position_input.description.strip()) or article is not None
        position = await self._price(position, reference_changed=True, description_given=description_given)
        positions = list(draft.positions)
        index = position_input.index if position_input.index is not None else self._closing_index(positions)
        positions.insert(min(index, len(positions)), position)
        changes: dict = {"positions": positions}
        if position_input.review_item_id is not None:
            changes["review_items"] = _resolve(draft, position_input.review_item_id, True)
        # A draft that started without a quote (details were missing) gets its number with its first position.
        if not draft.number and self.number_provider is not None:
            changes["number"] = self.number_provider()
        return await self._save(extraction_id, draft.model_copy(update=changes))

    async def update_position(self, extraction_id: str, position_id: str, position_update: DraftPositionUpdate) -> QuoteDraft:
        draft = await self.get_draft(extraction_id)
        index = _find_index(draft, position_id)
        position = draft.positions[index]
        changes = position_update.model_dump(exclude_none=True, exclude={"clear_manual_price", "supplier_article", "component_edits"})
        if position_update.component_edits is not None:
            changes["component_edits"] = position_update.component_edits
        if position_update.clear_manual_price:
            changes["manual_price"] = None
        if position_update.supplier_article is not None:
            # A supplier article brings its number, text and colours; the source says where it was read from.
            article = position_update.supplier_article
            changes.update(
                supplier_article=article,
                source=position_update.source if position_update.source in SUPPLIER_SOURCES else PositionSource.URL,
                product_reference=article.reference or None,
                description=position_update.description or article.description(),
                details=(
                    position_update.details
                    if position_update.details is not None
                    else _with_finishing_text(position.details, article.finishing_text, replace=False)
                ),
                color="",
                size="",
                finishing="",
                finishing_sides=0,
            )
        elif "product_reference" in changes or position_update.source not in (None, *SUPPLIER_SOURCES):
            # Back to the shop, a price list or a free line: the supplier article goes.
            changes["supplier_article"] = None
        if position.ancillary_for and position_update.component_edits is not None:
            # The position of the one-off costs carries the ERP article of its row (a new EK in the P-Konfig gives another step).
            row = next((edit for edit in position_update.component_edits if edit.key == OWN_ROW_KEY), None)
            if row is not None and row.reference.strip() and row.reference != (position.product_reference or ""):
                changes["product_reference"] = row.reference
                changes.setdefault("description", row.label)
        changed_fields = {key for key, value in changes.items() if getattr(position, key) != value}
        if changed_fields & MARGIN_FIELDS and position_update.margin_confirmed is None:
            changes["margin_confirmed"] = False
        if "color" in changed_fields and "description" not in changed_fields:
            # A chosen colour replaces the article's colour list in the text; back to the standard colour, the list returns.
            changes["description"] = await self._description_with_colour(position, changes["color"])
        updated = position.model_copy(update=changes)
        if changed_fields & PRICE_FIELDS:
            reference_changed = "product_reference" in changed_fields
            updated = await self._price(updated, reference_changed=reference_changed, description_given="description" in changed_fields)
        positions = list(draft.positions)
        positions[index] = updated
        return await self._save(extraction_id, draft.model_copy(update={"positions": positions}))

    # Prices a position again without a change of its own, e.g. after a local extension changed the rows it adds to the P-Konfig.
    async def reprice_position(self, extraction_id: str, position_id: str) -> QuoteDraft:
        draft = await self.get_draft(extraction_id)
        index = _find_index(draft, position_id)
        positions = list(draft.positions)
        positions[index] = await self._price(positions[index], reference_changed=False, description_given=True)
        return await self._save(extraction_id, draft.model_copy(update={"positions": positions}))

    # The P-Konfig of a position: its calculation with the tried values (colour, quantity, finishing), the shop's master data and a
    # suggestion for the text. Nothing is saved; the P-Konfig saves with update_position when the salesperson takes it over.
    async def configure_position(
        self, extraction_id: str, position_id: str, request: PositionConfigurationRequest
    ) -> PositionConfiguration:
        draft = await self.get_draft(extraction_id)
        position = draft.positions[_find_index(draft, position_id)]
        changes = request.model_dump(exclude_none=True, exclude={"component_edits"})
        if request.component_edits is not None:
            changes["component_edits"] = request.component_edits
        tried = position.model_copy(update=changes)
        if {key for key, value in changes.items() if getattr(position, key) != value} & PRICE_FIELDS:
            tried = await self._price(tried, reference_changed=False, description_given=True)
        calculation = self._calculation(tried)
        if tried.supplier_article is not None and tried.source in SUPPLIER_SOURCES:
            return PositionConfiguration(
                position=tried,
                calculation=calculation,
                suggested_description=tried.supplier_article.description(),
                suggested_details=_with_finishing_text(tried.details, tried.supplier_article.finishing_text, replace=True),
            )
        reference = (tried.product_reference or "").strip()
        if not reference:
            return PositionConfiguration(
                position=tried, calculation=calculation, suggested_description=tried.description, suggested_details=tried.details
            )
        shop = self.onlineshop_controller
        article = shop.article_info(reference, tried.variant_text) if shop is not None else None
        product = await self.quote_controller.find_product(reference)
        description = _with_colour(offer_text(product.description), tried.color) if product is not None else tried.description
        details = tried.details
        if article is not None and shop is not None and (finishing_text := shop.finishing_text(tried.finishing, tried.finishing_sides)):
            kept = [line for line in tried.details.splitlines() if line.strip() and not line.startswith(FINISHING_TEXT_PREFIX)]
            details = "\n".join([*kept, finishing_text])
        return PositionConfiguration(
            position=tried, calculation=calculation, article=article, suggested_description=description, suggested_details=details
        )

    async def update_review_item(self, extraction_id: str, item_id: str, resolved: bool) -> QuoteDraft:
        draft = await self.get_draft(extraction_id)
        return await self._save(
            extraction_id, draft.model_copy(update={"review_items": _resolve(draft, item_id, resolved)}), positions_changed=False
        )

    async def delete_position(self, extraction_id: str, position_id: str) -> QuoteDraft:
        draft = await self.get_draft(extraction_id)
        deleted = draft.positions[_find_index(draft, position_id)]
        # An article goes with the position of its one-off costs; without that position the costs go back into the article.
        dropped = {deleted.id} | {position.id for position in draft.positions if position.ancillary_for == deleted.id}
        positions = []
        for position in draft.positions:
            if position.id in dropped:
                continue
            if position.id == deleted.ancillary_for:
                position = await self._price(
                    position.model_copy(update={"ancillary_shown": False}), reference_changed=False, description_given=True
                )
            positions.append(position)
        return await self._save(extraction_id, draft.model_copy(update={"positions": positions}))

    # «Nebenkosten ausweisen» (Tim, 03.12.2026): the one-off costs leave the article's P-Konfig and price and become a position of their
    # own right below it, each article its own: EK what the suppliers charge, VP the next higher step of the ERP articles (see
    # QuoteCalculationController.ancillary_charge). Deleting that position puts the costs back into the article.
    async def show_ancillary(self, extraction_id: str, position_id: str) -> QuoteDraft:
        draft = await self.get_draft(extraction_id)
        index = _find_index(draft, position_id)
        article = draft.positions[index]
        if article.ancillary_shown or article.ancillary_for:
            raise ConflictError("The one-off costs of this position are already shown on their own")
        calculation = self._calculation(article)
        rows = [row for row in calculation.components if is_ancillary(row)] if calculation is not None else []
        if not rows or self.calculation_controller is None:
            raise ConflictError("The position has no one-off costs to show")
        charge = self.calculation_controller.ancillary_charge(rows, article.quantity)
        position = DraftPosition(
            id=generate_id(),
            source=PositionSource.MANUAL,
            type=QuoteLineType.EXTRA,
            product_reference=charge.reference or None,
            description=charge.label,
            quantity=1,
            unit=ANCILLARY_UNIT,
            ancillary_for=article.id,
            ancillary_purchase=charge.purchase_price,
            component_edits=[_ancillary_row(charge, rows, article.quantity)],
        )
        position = await self._price(position, reference_changed=True, description_given=True)
        shown = await self._price(article.model_copy(update={"ancillary_shown": True}), reference_changed=False, description_given=True)
        positions = list(draft.positions)
        positions[index] = shown
        positions.insert(index + 1, position)
        return await self._save(extraction_id, draft.model_copy(update={"positions": positions}))

    # The ids must be exactly those of the draft, in the new order.
    async def order_positions(self, extraction_id: str, order: DraftPositionOrder) -> QuoteDraft:
        draft = await self.get_draft(extraction_id)
        positions_by_id = {position.id: position for position in draft.positions}
        if sorted(order.position_ids) != sorted(positions_by_id):
            raise ConflictError("The new order must name every position of the draft exactly once")
        positions = [positions_by_id[position_id] for position_id in order.position_ids]
        return await self._save(extraction_id, draft.model_copy(update={"positions": positions}), positions_changed=False)

    # After a change of the positions the one-off costs are brought in line (see _ancillary_lines).
    async def _save(self, extraction_id: str, draft: QuoteDraft, positions_changed: bool = True) -> QuoteDraft:
        if positions_changed:
            draft = draft.model_copy(update={"positions": await self._ancillary_lines(list(draft.positions))})
        draft = draft.model_copy(update={"positions": await self._postage_line(draft)})
        extraction = await self.extraction_database.save_draft(extraction_id, draft)
        assert extraction.draft is not None
        return self._with_header_defaults(extraction.draft)

    # The one-off costs on the quote (Tim, 04.12.2026): a position of their own follows its article live; costs in the article price
    # (online shop articles have them in the export) show as one line «included» at CHF 0, also for several articles. The tool sets,
    # changes and removes that line; it goes when no article has costs in its price any more (e.g. all shown on their own).
    async def _ancillary_lines(self, positions: list[DraftPosition]) -> list[DraftPosition]:
        controller = self.calculation_controller
        included = controller.included_lines() if controller is not None else set()
        if controller is None or not included:
            return positions
        positions = await self._follow_articles(positions)
        wanted = []
        for position in positions:
            reference = position.product_reference or ""
            if position.closing or position.ancillary_for or position.ancillary_shown or reference in included:
                continue
            calculation = self._calculation(position)
            rows = [row for row in calculation.components if is_ancillary(row)] if calculation is not None else []
            if rows or position.finishing:
                wanted.append(controller.included_line(rows))
        lines = [position for position in positions if not position.ancillary_for and (position.product_reference or "") in included]
        kept = [position for position in positions if position not in lines]
        if not wanted:
            return kept
        reference = wanted[0] if len(set(wanted)) == 1 else controller.included_line([])
        line = lines[0] if lines else None
        if line is not None and line.product_reference == reference:
            return [position for position in positions if position not in lines[1:]]
        if line is None:
            line = DraftPosition(
                id=generate_id(), source=PositionSource.CATALOGUE, type=QuoteLineType.EXTRA, description="", quantity=1, unit=ANCILLARY_UNIT
            )
        line = await self._price(line.model_copy(update={"product_reference": reference}), reference_changed=True, description_given=False)
        if line.formula_price is None:
            # An «included» article the catalogue does not know: the line still says CHF 0.
            line = line.model_copy(update={"formula_price": 0.0, "note": NOTE_INCLUDED})
        if not line.description.strip():
            labels = {article.reference: article.label for article in self.get_pkonfig_articles().articles}
            line = line.model_copy(update={"description": labels.get(reference, reference)})
        if lines:
            return [line if position is lines[0] else position for position in positions if position not in lines[1:]]
        kept.insert(self._closing_index(kept), line)
        return kept

    # The postage line follows the Lieferung of the header (Tim, 08.12.2026): a postage line of another term becomes the line of the chosen
    # one (ErpHeaderOptions.postage_lines), with that article's text. A postage line the salesperson deleted is not added again.
    async def _postage_line(self, draft: QuoteDraft) -> list[DraftPosition]:
        options = self.get_header_options()
        wanted = options.postage_lines.get(draft.header.delivery_terms or options.default_delivery_terms, "")
        others = set(options.postage_lines.values()) - {wanted}
        if not wanted or not any((position.product_reference or "") in others for position in draft.positions):
            return list(draft.positions)
        product = await self.quote_controller.find_product(wanted)
        labels = {article.reference: article.label for article in self.get_pkonfig_articles().articles}
        positions = []
        for position in draft.positions:
            if (position.product_reference or "") not in others or position.ancillary_for:
                positions.append(position)
                continue
            # The P-Konfig of the old line belongs to its article; the new line gets its own.
            swapped = position.model_copy(update={"product_reference": wanted, "component_edits": [], "manual_price": None})
            if product is None:
                swapped = swapped.model_copy(update={"description": labels.get(wanted, wanted), "formula_price": 0.0})
            else:
                swapped = await self._price(swapped, reference_changed=True, description_given=False)
            positions.append(swapped)
        return positions

    # A position of the one-off costs takes the article's costs again when they changed (another finishing, technique ...), as long as
    # its EK is still the one it took; without costs left it goes and the article is priced with them again.
    async def _follow_articles(self, positions: list[DraftPosition]) -> list[DraftPosition]:
        controller = self.calculation_controller
        assert controller is not None
        articles = {position.id: position for position in positions}
        released: set[str] = set()
        followed = []
        for position in positions:
            article = articles.get(position.ancillary_for) if position.ancillary_for else None
            row = next((edit for edit in position.component_edits if edit.key == OWN_ROW_KEY), None)
            if article is None or row is None:
                followed.append(position)
                continue
            if position.ancillary_purchase is not None and abs(row.purchase_price - position.ancillary_purchase) >= 0.005:
                followed.append(position)
                continue
            calculation = self._calculation(article.model_copy(update={"ancillary_shown": False}))
            rows = [cost for cost in calculation.components if is_ancillary(cost)] if calculation is not None else []
            if not rows:
                released.add(article.id)
                continue
            charge = controller.ancillary_charge(rows, article.quantity)
            if abs(charge.purchase_price - row.purchase_price) < 0.005:
                followed.append(position.model_copy(update={"ancillary_purchase": charge.purchase_price}))
                continue
            edits = [
                _ancillary_row(charge, rows, article.quantity) if edit.key == OWN_ROW_KEY else edit for edit in position.component_edits
            ]
            changes: dict = {
                "component_edits": edits,
                "product_reference": charge.reference or None,
                "ancillary_purchase": charge.purchase_price,
            }
            if position.description == row.label:
                changes["description"] = charge.label
            followed.append(await self._price(position.model_copy(update=changes), reference_changed=False, description_given=True))
        if not released:
            return followed
        return [
            await self._price(position.model_copy(update={"ancillary_shown": False}), reference_changed=False, description_given=True)
            if position.id in released
            else position
            for position in followed
        ]

    async def _make_draft(self, extraction: Extraction) -> QuoteDraft:
        quote = extraction.adjustments[-1].quote if extraction.adjustments else extraction.quote
        # The sender of the first mail from outside the company is the customer's contact, unless the quote or the request names
        # another; the request's address, e-mail and phone fill what the quote leaves empty.
        sender = next((mail for mail in extraction.mails if not is_own_address(mail.sender_email, self.own_mail_domains)), None)
        values = {field.key: str(field.value).strip() for field in extraction.fields if field.value not in (None, "")}
        from_request = DraftCustomer(
            company=_first(values, COMPANY_FIELD_KEYS),
            contact=_first(values, CONTACT_FIELD_KEYS) or (sender.sender_name if sender else ""),
            salutation=_salutation(_first(values, TITLE_FIELD_KEYS), _first(values, CONTACT_FIELD_KEYS)),
            street=_first(values, STREET_FIELD_KEYS),
            postal_city=_first(values, POSTAL_CITY_FIELD_KEYS),
            email=(sender.sender_email if sender else "") or _first(values, EMAIL_FIELD_KEYS),
            phone=_first(values, PHONE_FIELD_KEYS),
        )
        review_items = [
            ReviewItem(id=generate_id(), kind=ReviewKind.CUSTOMER_QUESTION, text=REVIEW_CUSTOMER_QUESTION.format(question=question))
            for question in [_first(values, QUESTION_FIELD_KEYS)]
            if question
        ]
        if quote is None:
            return QuoteDraft(customer=from_request, review_items=review_items)
        empty = [line for line in quote.lines if _is_empty_line(line)]
        review_items = [
            *[ReviewItem(id=generate_id(), kind=ReviewKind.QUESTION_FOR_SALES, text=question) for question in quote.questions_for_sales],
            *[await self._missing_product_item(product.description, product.quantity) for product in quote.missing_products],
            *[
                ReviewItem(
                    id=generate_id(), kind=ReviewKind.QUESTION_FOR_SALES, text=REVIEW_EMPTY_LINE.format(description=line.description)
                )
                for line in empty
            ],
            *review_items,
        ]
        customer = _customer_from_quote(quote)
        filled = {key: value for key, value in from_request.model_dump().items() if value and not getattr(customer, key)}
        return QuoteDraft(
            number=quote.number,
            customer=customer.model_copy(update=filled),
            review_items=review_items,
            customer_name=quote.customer,
            title=quote.title,
            scope_of_work=quote.scope_of_work,
            terms=quote.terms,
            language=quote.language,
            positions=[
                await self._position_from_line(
                    line, _first(values, SIZE_FIELD_KEYS), _first(values, COLOUR_FIELD_KEYS), _first(values, ARTICLE_NUMBER_FIELD_KEYS)
                )
                for line in quote.lines
                if line not in empty
            ],
        )

    async def _missing_product_item(self, description: str, quantity: float) -> ReviewItem:
        suggestions = await self.shop_search(description, quantity, MAX_SUGGESTIONS) if self.shop_search is not None else []
        return ReviewItem(
            id=generate_id(),
            kind=ReviewKind.MISSING_PRODUCT,
            text=REVIEW_MISSING_PRODUCT.format(description=description),
            quantity=quantity,
            suggestions=suggestions,
        )

    # The position keeps the line's price as its formula price, so the draft prints exactly the quote it was made from.
    async def _position_from_line(self, line: QuoteLine, sizes: str = "", colour: str = "", article_number: str = "") -> DraftPosition:
        product = await self.quote_controller.find_product(line.product_reference) if line.product_reference else None
        # A shop article in the colour the line or the request names: that variant, and the text names only that colour (test case
        # 08.12.2026: the text listed all twelve colours of the pen). The variant of a supplier article number the request names
        # comes first; its colour may have another name in the request.
        shop = self.onlineshop_controller
        is_shop = product is not None and shop is not None and shop.find_article(product.product_reference) is not None
        chosen = (
            shop.numbered_colour(product.product_reference, f"{article_number} {line.details}")
            or shop.named_colour(product.product_reference, line.colour)
            or shop.named_colour(product.product_reference, line.details)
            or shop.named_colour(product.product_reference, colour)
            if is_shop and product is not None and shop is not None
            # Other articles take the colour the model read for the line as it is (guide: «Farben: Weiss» instead of the list).
            else line.colour.strip()
        )
        # The sizes of the request go to the shop articles that come in sizes (textiles).
        options = (
            self.onlineshop_controller.article_options(product.product_reference)
            if product is not None and sizes and self.onlineshop_controller is not None
            else None
        )
        # A free line (no catalogue price) gets no price from the model, also from older quotes with an estimate: it stays empty until
        # sales sets it (Tim, 02.12.2026).
        free = line.type == QuoteLineType.EXTRA
        return DraftPosition(
            size=sizes if options is not None and options.sizes else "",
            id=generate_id(),
            source=self._source(product),
            type=line.type,
            product_reference=line.product_reference,
            description=_with_colour(offer_text(line.description), chosen),
            details=line.details,
            color=chosen,
            quantity=line.quantity,
            unit=line.unit,
            finishing=line.finishing,
            finishing_sides=line.finishing_sides,
            formula_price=None if free else line.unit_price,
            note=NOTE_FREE_LINE if free else NOTE_FROM_QUOTE,
            closing=self._is_closing_reference(line.product_reference),
        )

    # The calculation of a position as the P-Konfig shows it, with the rows changed or added there; None without a calculation.
    def _calculation(self, position: DraftPosition) -> LineCalculation | None:
        if position.supplier_article is not None and position.source in SUPPLIER_SOURCES:
            if self.supplier_article_controller is None:
                return None
            priced = self.supplier_article_controller.price(position.supplier_article, position.quantity, SUPPLIER_SOURCES[position.source])
            if self.calculation_controller is not None:
                return self.calculation_controller.complete_line(
                    position.to_quote_line(),
                    priced.components,
                    position.component_edits,
                    priced.note,
                    without_ancillary=position.ancillary_shown,
                    position=position,
                )
            components = apply_component_edits(priced.components, position.component_edits, position.quantity)
            if position.ancillary_shown:
                components = [row for row in components if not is_ancillary(row)]
            return line_calculation(position.to_quote_line(), components, priced.note)
        # Every position has a P-Konfig (Tim, 03.12.2026), also one without an article number.
        if self.calculation_controller is None:
            return None
        return self.calculation_controller.calculate_line(
            position.to_quote_line(), position.variant_text, position.component_edits, position.ancillary_shown, position
        )

    # Prices the position by code; with rows changed or added in the P-Konfig the price is the P-Konfig's calculated price.
    async def _price(self, position: DraftPosition, reference_changed: bool, description_given: bool) -> DraftPosition:
        priced = await self._price_by_code(position, reference_changed, description_given)
        if priced.ancillary_for:
            # The position of the one-off costs stays right below its article, also with an article number of the closing lines.
            priced = priced.model_copy(update={"closing": False, "source": PositionSource.MANUAL})
        follows = self.calculation_controller is not None and self.calculation_controller.follows_extension(priced)
        if not priced.component_edits and not priced.ancillary_shown and not follows:
            return priced
        calculation = self._calculation(priced)
        if calculation is None or calculation.calculated_price is None:
            return priced
        note = (
            NOTE_ANCILLARY
            if priced.ancillary_for
            else NOTE_PKONFIG
            if priced.component_edits
            else NOTE_PKONFIG_PRICE
            if follows
            else NOTE_ANCILLARY_SHOWN
        )
        changes: dict = {"formula_price": calculation.calculated_price, "type": QuoteLineType.PRODUCT, "note": note}
        if priced.ancillary_for and self.calculation_controller is not None:
            changes["warning"] = self.calculation_controller.ancillary_warning(calculation)
        return priced.model_copy(update=changes)

    # Prices the position by code as a new quote would; a changed article also brings its description, unit and source along.
    async def _price_by_code(self, position: DraftPosition, reference_changed: bool, description_given: bool) -> DraftPosition:
        # A warning holds only for the shop price worked out below.
        position = position.model_copy(update={"warning": ""})
        if position.supplier_article is not None and position.source in SUPPLIER_SOURCES:
            return self._price_supplier_article(position)
        reference = (position.product_reference or "").strip()
        if not reference:
            source = position.source if position.source != PositionSource.SHOP else PositionSource.MANUAL
            return position.model_copy(update={"product_reference": None, "source": source, "type": QuoteLineType.EXTRA, "closing": False})
        product = await self.quote_controller.find_product(reference)
        if product is None:
            return position.model_copy(
                update={"formula_price": None, "type": QuoteLineType.EXTRA, "note": NOTE_UNKNOWN_ARTICLE, "source": PositionSource.MANUAL}
            )
        price = await self.quote_controller.price_article(
            product, position.quantity, position.finishing, position.finishing_sides, position.variant_text
        )
        source = self._source(product)
        changes: dict = {
            "closing": self._is_closing_reference(product.product_reference),
            "product_reference": product.product_reference,
            "source": source,
            "type": QuoteLineType.PRODUCT if price is not None else QuoteLineType.EXTRA,
            "formula_price": price,
            "note": self._source_note(product, source) if price is not None else NOTE_NO_PRICE,
            "warning": "; ".join(
                self.quote_controller.shop_warnings(
                    product, position.quantity, position.finishing, position.finishing_sides, position.variant_text
                )
            ),
        }
        if reference_changed:
            changes["unit"] = position.unit or product.unit
            if not description_given:
                changes["description"] = offer_text(product.description)
        return position.model_copy(update=changes)

    def _price_supplier_article(self, position: DraftPosition) -> DraftPosition:
        article = position.supplier_article
        assert article is not None
        if self.supplier_article_controller is None:
            return position.model_copy(update={"formula_price": None, "type": QuoteLineType.EXTRA, "note": NOTE_NO_PRICE})
        priced = self.supplier_article_controller.price(article, position.quantity, SUPPLIER_SOURCES[position.source])
        return position.model_copy(
            update={
                "closing": False,
                "product_reference": article.reference or None,
                "unit": position.unit or "Stk",
                "type": QuoteLineType.PRODUCT if priced.price is not None else QuoteLineType.EXTRA,
                "formula_price": priced.price,
                "note": priced.note,
            }
        )

    async def _description_with_colour(self, position: DraftPosition, colour: str) -> str:
        if colour.strip():
            return _with_colour(position.description, colour)
        reference = (position.product_reference or "").strip()
        product = await self.quote_controller.find_product(reference) if reference else None
        article_lines = offer_text(product.description).splitlines() if product is not None else []
        return _without_colour(position.description, next((line for line in article_lines if line.startswith(COLOUR_LINE_PREFIX)), None))

    def _source_note(self, product: Product, source: PositionSource) -> str:
        if source == PositionSource.SHOP:
            return NOTE_SHOP
        price_lists = self.quote_controller.price_list_controller
        return NOTE_PRICE_LIST if price_lists is not None and price_lists.is_priced_from_list(product) else NOTE_CATALOGUE

    def _source(self, product: Product | None) -> PositionSource:
        if product is None:
            return PositionSource.MANUAL
        return PositionSource.SHOP if self.quote_controller.is_shop_article(product) else PositionSource.CATALOGUE

    # New positions go before the closing lines at the end (ancillary costs, postage).
    def _closing_index(self, positions: list[DraftPosition]) -> int:
        index = len(positions)
        while index > 0 and self._is_closing(positions[index - 1]):
            index -= 1
        return index

    def _is_closing(self, position: DraftPosition) -> bool:
        return self._is_closing_reference(position.product_reference)

    def _is_closing_reference(self, reference: str | None) -> bool:
        return any((reference or "").startswith(prefix) for prefix in self.closing_line_prefixes)


# A free line without article and price that names only an article number or a cost word: it is left out of the draft and shown to
# sales as a question (test case 08.12.2026: two empty lines from one mail).
def _is_empty_line(line: QuoteLine) -> bool:
    if line.type != QuoteLineType.EXTRA or line.product_reference or line.unit_price:
        return False
    text = line.description.strip()
    customs = len(text) <= MAX_EMPTY_LINE_CHARS and any(word in text.casefold() for word in CUSTOMS_WORDS)
    return bool(_REFERENCE_ONLY.match(text)) or customs


def _is_colour_line(line: str) -> bool:
    return line.startswith((COLOUR_LINE_PREFIX, OLD_CHOSEN_COLOUR_LINE_PREFIX))


# The details with the finishing line a supplier article was read with (Tim, 08.12.2026). replace False keeps a finishing line that is
# already there (written from the request or by hand); replace True puts the article's line in its place («Neu generieren»).
def _with_finishing_text(details: str, finishing_text: str, replace: bool) -> str:
    text = finishing_text.strip()
    prefix = FINISHING_TEXT_PREFIX.strip()
    lines = [line for line in details.splitlines() if line.strip()]
    present = any(line.startswith(prefix) for line in lines)
    if not text or (present and not replace):
        return details
    if not text.startswith(prefix):
        text = f"{FINISHING_TEXT_PREFIX}{text}"
    return "\n".join([*(line for line in lines if not line.startswith(prefix)), text])


# The article text with only the chosen colour in its colour line ("Farben: Rot, Blau" -> "Farben: Blau"); without a colour the text
# stays as it is.
def _with_colour(description: str, colour: str) -> str:
    if not colour.strip():
        return description
    lines = description.splitlines()
    colour_line = f"{COLOUR_LINE_PREFIX} {colour.strip()[:1].upper()}{colour.strip()[1:]}"
    for index, line in enumerate(lines):
        if _is_colour_line(line):
            lines[index] = colour_line
            return "\n".join(lines)
    # bb's structure: title, directly below it one attribute per line, the colour first (older texts have a blank line after the title).
    after_title = 2 if len(lines) >= 2 and not lines[1].strip() else 1
    return "\n".join([*lines[:after_title], colour_line, *lines[after_title:]])


# The article text without a chosen colour: the article's colour list comes back (or the colour line goes if there is none).
def _without_colour(description: str, colours: str | None) -> str:
    lines = description.splitlines()
    for index, line in enumerate(lines):
        if _is_colour_line(line):
            if colours is not None:
                lines[index] = colours
            else:
                del lines[index]
            return "\n".join(lines)
    return description


def _first(values: dict[str, str], keys: tuple[str, ...]) -> str:
    return next((values[key] for key in keys if values.get(key)), "")


def _salutation(title: str, contact: str) -> str:
    last_name = contact.split()[-1] if contact.split() else ""
    return SALUTATION_FORMAT.format(title=title, last_name=last_name) if title and last_name else ""


def _resolve(draft: QuoteDraft, item_id: str, resolved: bool) -> list[ReviewItem]:
    if all(item.id != item_id for item in draft.review_items):
        raise NotFoundError("Review item", item_id)
    return [item.model_copy(update={"resolved": resolved}) if item.id == item_id else item for item in draft.review_items]


# The row of the position of the one-off costs: one row with their EK and the VP of the step, kept like a row the salesperson changed.
def _ancillary_row(charge: AncillaryCharge, rows: list[CalculatedComponent], quantity: float) -> CalculationComponent:
    pieces = quantity if quantity > 0 else 1
    parts = "; ".join(f"{row.label} {row.cost_price_per_unit * pieces:.2f}" for row in rows)
    return CalculationComponent(
        position=10,
        reference=charge.reference,
        label=charge.label,
        group=ComponentGroup.ANCILLARY,
        purchase_price=charge.purchase_price,
        sales_price=charge.sales_price,
        flat=True,
        fixed_price=True,
        source=ANCILLARY_SOURCE,
        note=f"EK aus der Position darüber: {parts}",
        key=OWN_ROW_KEY,
        edited=True,
    )


def _find_index(draft: QuoteDraft, position_id: str) -> int:
    index = next((index for index, position in enumerate(draft.positions) if position.id == position_id), None)
    if index is None:
        raise NotFoundError("Position", position_id)
    return index


# The quote's address is company, contact, street and postal code with city, each left out when empty (see QuoteTemplateController).
def _customer_from_quote(quote: Quote) -> DraftCustomer:
    lines = list(quote.address)
    if lines and lines[0] == quote.company:
        lines.pop(0)
    if lines and lines[0] == quote.contact:
        lines.pop(0)
    return DraftCustomer(
        company=quote.company,
        contact=quote.contact,
        salutation=quote.salutation,
        street=lines[0] if len(lines) >= 2 else "",
        postal_city=lines[-1] if lines else "",
    )
