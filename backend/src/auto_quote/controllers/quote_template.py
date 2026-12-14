import csv
import json
import threading
from datetime import date
from pathlib import Path

from loguru import logger

from auto_quote.models.quote import Quote, QuoteLine
from auto_quote.models.quote_template import QuoteTemplate
from auto_quote.utils.line_order import arranged_lines


class QuoteTemplateController:
    """Completes a quote with what the template layout needs and the model cannot know: the quote number, the customer's address and,
    for a contact in the customer file, the salutation (Herr/Frau cannot be told from a name)."""

    def __init__(self, template: QuoteTemplate, template_folder: Path):
        self.template = template
        self.template_folder = template_folder
        self._number_lock = threading.Lock()

    # A new quote gets the next number; an adjusted quote keeps the number of the quote it replaces.
    def complete_quote(self, quote: Quote, previous_quote: Quote | None) -> Quote:
        number = previous_quote.number if previous_quote is not None and previous_quote.number else self.next_number()
        rows = self._find_customer_rows(quote.company)
        contact_row = _find_contact_row(rows, quote.contact)
        contact, salutation = quote.contact, quote.salutation
        if contact_row is not None and contact_row.get("anrede", "").strip():
            contact = _format(self.template.contact_format, contact_row)
            salutation = _format(self.template.salutation_format, contact_row)
        address = [rows[0]["firma"] if rows else quote.company, contact]
        if rows:
            address += [rows[0].get("strasse", ""), rows[0].get("plz_ort", "")]
        else:
            logger.warning(f"Customer {quote.company!r} is not in the customer file; the quote address has no street and city")
        return quote.model_copy(
            update={
                "number": number,
                "contact": contact,
                "salutation": salutation,
                "address": [line.strip() for line in address if line and line.strip()],
                "lines": self._order_lines(quote.lines),
            }
        )

    # The articles first with their cost lines, the other closing lines (sample, postage) last, whatever order the model or the
    # line type gave (utils/line_order.py); separators are added only when the quote is printed or handed over.
    def _order_lines(self, lines: list[QuoteLine]) -> list[QuoteLine]:
        return arranged_lines(
            lines, self.template.closing_line_prefixes, self.template.article_cost_prefixes, other_words=self.template.other_cost_words
        )

    # Provisional bb scheme (Tim, 30.11.2026): YYMMDD followed by the three-digit count of the day, e.g. 261130001 for the first quote
    # on 30.11.2026 (a 1000th quote on one day would get four digits), behind the template's prefix: the tool's numbers stay apart
    # from the ERP's (Tim, 02.12.2026).
    def next_number(self) -> str:
        if self.template.test.number:
            return self.template.test.number
        counter_path = self.template_folder / self.template.numbering.counter_file
        today = date.today()
        with self._number_lock:
            counter = json.loads(counter_path.read_text(encoding="utf-8")) if counter_path.is_file() else {}
            count = int(counter.get("count", 0)) + 1 if counter.get("date") == today.isoformat() else self.template.numbering.start
            counter_path.write_text(json.dumps({"date": today.isoformat(), "count": count}), encoding="utf-8")
        return f"{self.template.numbering.prefix}{today:%y%m%d}{count:03d}"

    def _find_customer_rows(self, company: str) -> list[dict[str, str]]:
        if not self.template.customers_file or not company.strip():
            return []
        customers_path = self.template_folder / self.template.customers_file
        if not customers_path.is_file():
            return []
        with customers_path.open(encoding="utf-8-sig", newline="") as customers_file:
            return [row for row in csv.DictReader(customers_file, delimiter=";") if _normalize(row.get("firma", "")) == _normalize(company)]


# The contact matches when its first and last name both appear in the contact the model read from the request.
def _find_contact_row(rows: list[dict[str, str]], contact: str) -> dict[str, str] | None:
    words = set(_normalize(contact).split())
    return next(
        (
            row
            for row in rows
            if row.get("nachname", "").strip()
            and _normalize(row["nachname"]) in words
            and (not row.get("vorname", "").strip() or _normalize(row["vorname"]) in words)
        ),
        None,
    )


def _format(text_format: str, row: dict[str, str]) -> str:
    return " ".join(text_format.format(**{key: (value or "").strip() for key, value in row.items() if key}).split())


def _normalize(name: str) -> str:
    return " ".join(name.casefold().split())
