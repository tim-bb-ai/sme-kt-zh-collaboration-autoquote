from datetime import date
from enum import StrEnum

from loguru import logger
from pydantic import BaseModel

from auto_quote.models.quote import QuoteLanguage


# A quote template reproduces a company's own quote layout: fixed texts, header and footer images, fonts, lines and positions.
# It lives in data/quote_template/template.json (with its files next to it); without it the default layout is used.
# Positions are in mm from the top left corner of an A4 page; y values are text baselines. The defaults were measured on bb's quote
# as its ERP prints it (F01, 16.11.2026).


class TemplateFonts(BaseModel):
    # TrueType files relative to the template folder: the regular weight and, for emphasised texts, a medium or bold weight.
    regular: str
    medium: str | None = None
    # Advance widths and kerning pairs (scripts/build_font_metrics.py), so text runs as wide as in Word. Without them there is no kerning.
    metrics: str | None = None
    medium_metrics: str | None = None


class TemplateTextSizes(BaseModel):
    # Size the glyphs are drawn at, and the size Word laid them out at (the character positions follow the layout size).
    small: float = 7.56
    small_layout: float = 7.5
    large: float = 9.48
    large_layout: float = 9.5
    # Rounds each character position to this grid (dots per inch); none fitted bb's quote better than exact positions.
    layout_grid_dpi: int | None = None


class TemplateEmphasis(BaseModel):
    # Texts set in the medium weight.
    title: bool = True
    table_header: bool = True
    notice: bool = True
    # Indices of the greeting lines, e.g. [1] for the company name below "Freundliche Grüsse".
    greeting_lines: list[int] = [1]


class TemplateInfoField(StrEnum):
    PAYMENT_TERMS = "payment_terms"
    DELIVERY_TEXTS = "delivery_texts"


class TemplateInfoBlock(BaseModel):
    label: str
    # Printed when the quote has no value for the block's field (and always for a block without a field).
    lines: list[str]
    # The quote's own value for this block (Quote.payment_terms, Quote.delivery_texts), as chosen in the header fields.
    field: TemplateInfoField | None = None


class TemplateColumns(BaseModel):
    reference: str
    description: str
    quantity: str
    price: str
    total: str


class TemplateTest(BaseModel):
    # Fixed values while comparing the tool's quote with a reference quote; leave empty in normal use.
    issue_date: date | None = None
    number: str | None = None


class TemplateNumbering(BaseModel):
    # The date and count of the last quote number are kept in this file, relative to the template folder; each day's count starts at start.
    counter_file: str = "quote_numbers.json"
    start: int = 1
    # Put in front of the tool's numbers, so they never look like the numbers the ERP gives its own quotes (Tim, 02.12.2026).
    prefix: str = ""


class TemplateLayout(BaseModel):
    left: float = 21.04
    right: float = 201.7
    # Last baseline above the footer image; the images themselves span the page width and keep their aspect ratio.
    content_bottom: float = 272.0
    line_height: float = 3.793
    large_line_height: float = 4.798

    # Horizontal lines (thickness in pt, from rule_left to rule_right); a line set to None is not drawn.
    rule_thickness: float = 0.14
    rule_left: float = 21.04
    rule_right: float = 201.65
    # Below the title, measured from the title's baseline (also on following pages).
    title_rule_offset: float | None = 1.65
    # Below the payment / delivery / contact block.
    info_rule_top: float | None = 139.52
    # Above the conditions (MWST, Muster), measured up from their first baseline; this line reaches a little further right.
    conditions_rule_offset: float | None = 5.14
    conditions_rule_right: float = 202.07
    # Grey bar behind the table header, from above to below its baseline; colour as hex, None for no bar.
    table_header_bar_color: str | None = "#c0c0c0"
    table_header_bar_above: float = 4.72
    table_header_bar_below: float = 1.93

    address_top: float = 58.0
    date_top: float = 115.29
    title_top: float = 126.3
    page_label_left: float = 186.64
    page_number_left: float = 193.78
    # The page number sits slightly higher than the larger title on the same line.
    page_number_offset: float = -0.04
    info_top: float = 131.38
    info_line_heights: list[float] = [3.43, 3.51]
    info_value_right: float = 102.14
    info_right_label_left: float = 122.37
    info_right_value_right: float = 201.6
    salutation_top: float = 146.15
    intro_top: float = 153.73
    intro_line_height: float = 3.85
    table_header_top: float = 165.34

    description_left: float = 51.1
    description_width: float = 90.6
    # Right edges of the column headers and of the values below them.
    quantity_header_right: float = 159.26
    price_header_right: float = 179.32
    total_header_right: float = 201.66
    quantity_right: float = 159.4
    price_right: float = 179.41
    total_right: float = 201.42
    description_offset: float = 0.0
    first_row_gap: float = 6.65
    row_gap: float = 6.27
    # Added after a row that has details (the finishing line), as measured on the reference quote.
    details_row_extra_gap: float = 0.88

    notice_gap: float = 10.03
    notice_line_height: float = 3.81
    notice_centre: float = 111.33
    conditions_gap: float = 14.19
    conditions_tab: float = 31.21
    conditions_line_height: float = 3.81
    closing_gap: float = 7.58
    greeting_gap: float = 7.58
    greeting_line_height: float = 3.77
    signature_gap: float = 11.39

    # The last baseline of the conditions block (conditions, closing, greeting, signature) when it sits at the bottom of the last page
    # like in the ERP: rows and notice flow, the block goes to a new page when it does not fit below them. None: the block follows the
    # notice, and the last article, the closing rows and the texts below stay together.
    conditions_bottom: float | None = None

    # Following pages: the date (None: none), the title line with the page number, then the table header and the remaining rows.
    next_page_date_top: float | None = None
    next_page_title_top: float = 50.0
    next_page_table_header_top: float = 59.2
    # From the table header of a following page to the notice when the notice starts that page; None: notice_gap.
    next_page_notice_gap: float | None = None


GERMAN_MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"]


# The fixed texts of the template in another language (e.g. English for a customer abroad); a text left out stays as in the template.
# The positions, title and salutation are translated by the model (see TranslationController), the amounts stay in CHF.
class TemplateTranslation(BaseModel):
    place: str | None = None
    date_format: str | None = None
    month_names: list[str] | None = None
    title_format: str | None = None
    page_label: str | None = None
    page_format: str | None = None
    info_left: list[TemplateInfoBlock] | None = None
    info_right: TemplateInfoBlock | None = None
    intro: list[str] | None = None
    columns: TemplateColumns | None = None
    notice: str | None = None
    conditions: list[str] | None = None
    closing: str | None = None
    greeting: list[str] | None = None
    signature: str | None = None


class QuoteTemplate(BaseModel):
    fonts: TemplateFonts
    sizes: TemplateTextSizes = TemplateTextSizes()
    layout: TemplateLayout = TemplateLayout()
    emphasis: TemplateEmphasis = TemplateEmphasis()
    header_image: str | None = None
    footer_image: str | None = None
    place: str
    # Language of the texts below; the quote of a customer abroad uses translations (see TemplateTranslation).
    language: QuoteLanguage = QuoteLanguage.GERMAN
    # Fields: {place}, {day}, {month} (from month_names), {month_number}, {year}
    date_format: str = "{place}, {day}. {month} {year}"
    month_names: list[str] = GERMAN_MONTHS
    # Fields: {number}, {title}
    title_format: str = "{title}"
    page_label: str = "Seite"
    # Fields: {page}, {pages}
    page_format: str = "{page} von {pages}"
    info_left: list[TemplateInfoBlock] = []
    info_right: TemplateInfoBlock | None = None
    intro: list[str] = []
    columns: TemplateColumns
    # Centred below the positions; line breaks are kept and long lines wrap.
    notice: str = ""
    # A tab moves the text to layout.conditions_tab.
    conditions: list[str] = []
    closing: str = ""
    greeting: list[str] = []
    signature: str = ""
    # Lines without a price (e.g. "Drucknebenkosten inklusive") show no price and no amount instead of 0.00.
    blank_zero_prices: bool = True
    # Order of the lines: a line whose reference starts with one of these prefixes comes after all other lines, in the order of the
    # prefixes (e.g. ancillary costs, then postage). All other lines, catalogue products and lines without a reference alike, come
    # first and keep the order the model gave them.
    closing_line_prefixes: list[str] = []
    # Cost lines of an article (e.g. print costs included): they stay below the articles they belong to; the same price-free cost
    # lines for all articles appear once, others per block of articles with a separator line (utils/line_order.py).
    article_cost_prefixes: list[str] = []
    # Words of other costs (guide: «sonstige», e.g. a surcharge for air freight, assembly): a line without a catalogue reference whose
    # first line has one of them comes after the other closing lines and before the last closing prefix (postage).
    other_cost_words: list[str] = []
    # Text of the separator line; without it no separator is printed.
    separator_text: str = ""
    numbering: TemplateNumbering = TemplateNumbering()
    # CSV (semicolon separated, UTF-8), one row per contact person, relative to the template folder. Columns: firma, strasse,
    # plz_ort, and for the contact anrede, vorname, nachname. The address and, for a known contact, the salutation come from it.
    customers_file: str | None = None
    # Fields: the columns of the customer file. Used when the contact of the request is found in the customer file.
    contact_format: str = "{anrede} {vorname} {nachname}"
    salutation_format: str = "Guten Tag {anrede} {nachname}"
    # Mail domains of the company itself: a mail from such an address was forwarded or typed in by a salesperson, so its sender is
    # not the customer (no customer e-mail, no reply address).
    own_mail_domains: list[str] = []
    test: TemplateTest = TemplateTest()
    translations: dict[QuoteLanguage, TemplateTranslation] = {}

    # The template with its fixed texts in the given language; without a translation for it the texts stay as they are.
    def for_language(self, language: QuoteLanguage) -> QuoteTemplate:
        if language == self.language:
            return self
        translation = self.translations.get(language)
        if translation is None:
            logger.warning(f"The quote template has no {language} texts; the quote is printed with the {self.language} texts")
            return self
        update = translation.model_dump(exclude_none=True)
        # Translated info blocks keep the field of the block at the same place.
        if translation.info_left is not None:
            update["info_left"] = [
                {**block, "field": block.get("field") or (self.info_left[index].field if index < len(self.info_left) else None)}
                for index, block in enumerate(update["info_left"])
            ]
        return QuoteTemplate.model_validate({**self.model_dump(), **update, "language": language, "translations": {}})
