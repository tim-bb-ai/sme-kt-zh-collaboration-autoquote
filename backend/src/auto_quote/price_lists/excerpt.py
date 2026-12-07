from datetime import datetime
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from auto_quote.price_lists.models import CatalogueEntry, SupplierArticle, SupplierConfig


# An excerpt of a supplier price list for the reference links of a quote (Tim, 07.12.2026: «einen Auszug der PL» as <number>_Preise):
# the articles of the catalogue product with their list and purchase prices, and the supplier's finishing prices. It holds purchase
# prices, so it only goes to the ERP handover, never to the customer.


def price_list_excerpt_pdf(
    entry: CatalogueEntry,
    supplier: SupplierConfig,
    articles: list[SupplierArticle],
    quote_number: str,
    line_numbers: list[int],
    finishing_id: str,
    created: datetime,
) -> bytes:
    styles = getSampleStyleSheet()
    small = styles["BodyText"].clone("small", fontSize=8, leading=10)
    story: list = [Paragraph("Auszug Preisliste", styles["Heading2"])]
    files = sorted({article.source_file for article in articles})
    bases = sorted({article.basis.hint for article in articles if article.basis is not None and article.basis.hint})
    info = [
        ("Lieferant", f"{supplier.supplier_number} {supplier.supplier_name}".strip()),
        ("Preisliste", ", ".join(files)),
        ("Preisbasis", ", ".join(bases) or "nicht angegeben"),
        ("Offerte", f"{quote_number}, Position {', '.join(str(number) for number in line_numbers)}"),
        ("Erstellt", f"{created:%d.%m.%Y %H:%M} von Auto Quote"),
    ]
    story.append(
        _table([[Paragraph(label, small), Paragraph(escape(value), small)] for label, value in info], [30 * mm, 140 * mm], header=False)
    )
    story.append(Spacer(1, 6 * mm))

    colours = {number: colour for colour, number in entry.article_numbers.items()}
    rows = [["Artikelnr", "Bezeichnung", "Farbe", "Währung", "Listenpreis", "EK"]]
    for article in sorted(articles, key=lambda article: article.article_number != entry.main_article_number):
        rows.append(
            [
                article.article_number,
                Paragraph(escape(article.name), small),
                colours.get(article.article_number, ""),
                article.currency,
                _amount(article.list_price),
                _amount(article.purchase_price),
            ]
        )
    story.append(Paragraph("Artikel", styles["Heading4"]))
    story.append(_table(rows, [28 * mm, 70 * mm, 22 * mm, 16 * mm, 20 * mm, 18 * mm]))

    if supplier.finishings:
        story.append(Spacer(1, 6 * mm))
        story.append(Paragraph("Veredelungen", styles["Heading4"]))
        rows = [["Veredelung", "Preis pro Seite", "ab Menge", "Preis ab Menge", "Einmalkosten"]]
        for option in supplier.finishings:
            label = option.label + (" (offeriert)" if option.id == finishing_id else "")
            setup = ", ".join(f"{name} {_amount(price)}" for name, price in option.setup_costs.items())
            rows.append(
                [
                    Paragraph(escape(label), small),
                    _amount(option.price_per_side),
                    _amount(option.tier_quantity, 0),
                    _amount(option.tier_price_per_side),
                    Paragraph(escape(setup), small),
                ]
            )
        story.append(_table(rows, [60 * mm, 25 * mm, 20 * mm, 25 * mm, 44 * mm]))

    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm, bottomMargin=18 * mm).build(story)
    return buffer.getvalue()


def _table(rows: list, widths: list[float], header: bool = True) -> Table:
    table = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
    style = [
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
    ]
    if header:
        style += [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E6E6E6")), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold")]
    table.setStyle(TableStyle(style))
    return table


def _amount(value: float | None, decimals: int = 2) -> str:
    return "" if value is None else f"{value:,.{decimals}f}".replace(",", "'")
