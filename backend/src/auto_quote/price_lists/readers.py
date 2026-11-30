import re
from pathlib import Path

from openpyxl import load_workbook
from pydantic import BaseModel
from pypdf import PdfReader


# Price lists come in many shapes. The readers find the article rows by their headers (Excel) or by the shape of a line (PDF):
# an article number, a name and one or more prices. They read what is printed and leave the price basis to price_basis.py.

HEADER_SEARCH_ROWS = 40
PREFERRED_SHEET_NAMES = ("de", "deutsch", "preisliste")

_ARTICLE_HEADER = re.compile(r"artikel\s*-?\s*n(?:umme)?r|art\.?\s*-?\s*nr|\bsku\b|bestell\s*-?\s*n(?:umme)?r|item\s*no", re.IGNORECASE)
_NAME_HEADER = re.compile(r"beschreibung|bezeichnung|artikelname|artikeltext|description", re.IGNORECASE)
_LIST_PRICE_HEADER = re.compile(r"listen?\s*preis|list\s*price|brutto", re.IGNORECASE)
_NET_PRICE_HEADER = re.compile(r"netto|einkaufspreis|\bEK\b|net\s*price", re.IGNORECASE)
_ORIGIN_HEADER = re.compile(r"herkunft|ursprung|origin", re.IGNORECASE)

_PRICE_TOKEN = re.compile(r"^\d{1,3}(?:'?\d{3})*\.\d{2}$")
# Starts with a letter or digit, contains a digit, at least four characters (so "1.1" or "-4.0022" in a footnote are not articles).
_ARTICLE_TOKEN = re.compile(r"^(?=.*\d)\w[\w./-]{3,}$")


class RawArticle(BaseModel):
    article_number: str
    name: str
    list_price: float | None
    net_price: float | None
    origin: str = ""


class PriceListContent(BaseModel):
    articles: list[RawArticle]
    # Text of the head of the document (title, notes, column headers), to find hints on the price basis and the currency.
    document_text: str


def read_price_list(path: Path) -> PriceListContent | None:
    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xlsm"):
        return _read_excel(path)
    if suffix == ".pdf":
        return _read_pdf(path)
    return None


def _read_excel(path: Path) -> PriceListContent:
    workbook = load_workbook(path, read_only=True, data_only=True)
    contents = [_read_sheet(list(sheet.iter_rows(values_only=True))) for sheet in workbook.worksheets]
    names = [sheet.title.strip().casefold() for sheet in workbook.worksheets]
    workbook.close()
    # A list in several languages has the same articles on several sheets: the German one is taken, otherwise the largest.
    preferred = [content for name, content in zip(names, contents, strict=True) if name in PREFERRED_SHEET_NAMES and content.articles]
    return preferred[0] if preferred else max(contents, key=lambda content: len(content.articles))


def _read_sheet(rows: list[tuple]) -> PriceListContent:
    head_text = "\n".join(" ".join(str(cell) for cell in row if cell is not None) for row in rows[:HEADER_SEARCH_ROWS])
    for header_index, row in enumerate(rows[:HEADER_SEARCH_ROWS]):
        headers = [str(cell).strip() if cell is not None else "" for cell in row]
        article_column = _find_column(headers, _ARTICLE_HEADER)
        list_column = _find_column(headers, _LIST_PRICE_HEADER)
        net_column = _find_column(headers, _NET_PRICE_HEADER)
        if article_column is None or (list_column is None and net_column is None):
            continue
        name_column = _find_column(headers, _NAME_HEADER)
        origin_column = _find_column(headers, _ORIGIN_HEADER)
        articles = []
        for data_row in rows[header_index + 1 :]:
            article = _cell_text(data_row, article_column)
            list_price = _cell_number(data_row, list_column)
            net_price = _cell_number(data_row, net_column)
            if not article or not (list_price or net_price):
                continue
            articles.append(
                RawArticle(
                    article_number=article,
                    name=_cell_text(data_row, name_column),
                    list_price=list_price or None,
                    net_price=net_price or None,
                    origin=_cell_text(data_row, origin_column),
                )
            )
        return PriceListContent(articles=articles, document_text=head_text)
    return PriceListContent(articles=[], document_text=head_text)


def _read_pdf(path: Path) -> PriceListContent:
    pages = [page.extract_text() or "" for page in PdfReader(path).pages]
    articles: dict[str, RawArticle] = {}
    for page in pages:
        for line in page.splitlines():
            article = _parse_pdf_line(line)
            # The same article can appear on several pages (e.g. in a section and in an overview); the first one counts.
            if article is not None and article.article_number not in articles:
                articles[article.article_number] = article
    return PriceListContent(articles=list(articles.values()), document_text="\n".join(pages))


# A line such as "38 1.3603 Spartan, 91 mm, rot 17.35 25.00 CH 82119300": an optional page number, the article number, the name,
# then the prices. The first price is the list price, as the column headers of such lists print it before the retail price.
def _parse_pdf_line(line: str) -> RawArticle | None:
    tokens = line.split()
    price_indexes = [index for index, token in enumerate(tokens) if _PRICE_TOKEN.match(token)]
    if not price_indexes:
        return None
    first_price = price_indexes[0]
    article_index = next(
        (
            index
            for index, token in enumerate(tokens[:first_price])
            if _ARTICLE_TOKEN.match(token) and not _PRICE_TOKEN.match(token) and (re.search(r"[./_-]", token) or len(token) >= 5)
        ),
        None,
    )
    if article_index is None or first_price - article_index < 2:
        return None
    after_prices = tokens[price_indexes[-1] + 1 :]
    origin = after_prices[0] if after_prices and re.fullmatch(r"[A-Z]{2}", after_prices[0]) else ""
    return RawArticle(
        article_number=tokens[article_index],
        name=" ".join(tokens[article_index + 1 : first_price]),
        list_price=float(tokens[first_price].replace("'", "")),
        net_price=None,
        origin=origin,
    )


def _find_column(headers: list[str], pattern: re.Pattern[str]) -> int | None:
    return next((index for index, header in enumerate(headers) if pattern.search(header)), None)


def _cell_text(row: tuple, column: int | None) -> str:
    if column is None or column >= len(row) or row[column] is None:
        return ""
    return " ".join(str(row[column]).split())


def _cell_number(row: tuple, column: int | None) -> float | None:
    if column is None or column >= len(row) or row[column] is None:
        return None
    value = row[column]
    if isinstance(value, int | float):
        return float(value)
    try:
        return float(str(value).replace("'", "").replace(",", "."))
    except ValueError:
        return None
