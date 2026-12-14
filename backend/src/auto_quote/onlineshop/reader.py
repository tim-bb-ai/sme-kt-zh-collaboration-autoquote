import csv
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import ijson

from auto_quote.onlineshop.models import (
    DiscountStep,
    LeadTime,
    PriceTier,
    PrintPosition,
    PrintTechnique,
    ShopArticle,
    ShopIndex,
    ShopVariant,
    SupplierFactors,
)


# Reads the exports of the shop's PIM: the product export (JSON, about 1 GB, one record per head article, variant, printing technique,
# discount group and supplier) and, for older exports whose printing techniques lack the sales price of the one-off costs, the
# printing techniques as CSV. A full export carries the techniques with all prices itself; the CSV then only adds techniques the JSON
# lacks. The JSON is read as a stream, record by record, so it never has to fit into memory as a whole.

ARTICLE_FAMILY_PREFIX = "article_"
TECHNIQUE_FAMILY = "drucktechnik"
ERP_DESIGNATION_FIELD = "Druckbezeichnung_eNVenta-de_CH"
ERP_ARTICLE_PATTERN = re.compile(r"\d+_[A-Za-z0-9_.\-]+")
DISCOUNT_GROUP_FAMILY = "rabattgruppe"
SUPPLIER_FAMILY = "lieferant"
# The export's colour fields of a variant: the main colour, then the colours of further parts (e.g. clip, button).
COLOUR_SUFFIXES = ("", "_2", "_3")
TECHNIQUE_LABEL_PREFIX = "Veredelung:"
CSV_DELIMITER = ";"
LANGUAGE_SUFFIX = "-de_CH"
# Product-related attributes the shop's RPA robot writes into the article text when the PIM has a value (bb's guide, «Block 7»), in its
# order: label, PIM field, kind of value («flag»: 1 = Ja; «number»: decimal comma; otherwise the text, «~» separating several values).
PRODUCT_ATTRIBUTES = (
    ("Recyclebar", "recyclable", "flag"),
    ("Minenfarbe", "penInkColor", ""),
    ("BT-Version", f"btversion{LANGUAGE_SUFFIX}", ""),
    ("Minentyp", f"penrefilltype{LANGUAGE_SUFFIX}", ""),
    ("Grösse Textilien", f"size_textiles{LANGUAGE_SUFFIX}", "sizes"),
    ("Geschlecht", f"gender{LANGUAGE_SUFFIX}", ""),
    ("Grammatur/Gewicht", f"grammatur{LANGUAGE_SUFFIX}", ""),
    ("Oeko Tex Zertifizierungsnummer", "oekotex", ""),
    ("Recycelter Inhalt in Prozent", "recycled_content_percent", "number"),
    ("Verschlussart der Mütze", f"hatclosuretype{LANGUAGE_SUFFIX}", ""),
    ("Umfang der Mütze (cm)", f"circumferencecm{LANGUAGE_SUFFIX}", "number"),
    ("Wasserdichtigkeitsniveau", f"waterprooflevel{LANGUAGE_SUFFIX}", ""),
    ("Ladestecker", f"chargingconnectortype{LANGUAGE_SUFFIX}", ""),
    ("Kabellänge in cm", f"chargingcablelengthcm{LANGUAGE_SUFFIX}", "number"),
    ("Betriebszeit in Stunden", f"operatingtimehours{LANGUAGE_SUFFIX}", "number"),
    ("Input", f"input{LANGUAGE_SUFFIX}", ""),
    ("Output", f"output{LANGUAGE_SUFFIX}", ""),
    ("Nachfüllung", "refill", ""),
    ("Batterie inkludiert", f"battery_included{LANGUAGE_SUFFIX}", ""),
    ("Kapazität mAh", f"kapazitaet_mah{LANGUAGE_SUFFIX}", ""),
    ("Anzahl Batterien", "amount_batteries", "number"),
    ("Mikrowellenfest", "ismicrowavesafe", "flag"),
    ("Batterie", f"battery{LANGUAGE_SUFFIX}", ""),
    ("Spülmaschinenfest", "isdishwashersafe", "flag"),
    ("Hält warm (h)", "hours_hot", "number"),
    ("Hält kühl (h)", "hours_cold", "number"),
    ("Auslaufsicherheit", f"leak_prevention{LANGUAGE_SUFFIX}", ""),
    ("Materialdicke (cm)", f"thickness{LANGUAGE_SUFFIX}", "number"),
    ("UV 400-Filter", "hasuv400filter", "flag"),
    ("Format", f"format{LANGUAGE_SUFFIX}", ""),
    ("Windproof", "windproof", "flag"),
    ("Geschmack", f"geschmack{LANGUAGE_SUFFIX}", ""),
    ("Mindesthaltbarkeit", f"mindesthaltbarkeit{LANGUAGE_SUFFIX}", ""),
    ("Anzahl Segmente", "amount_panels", "number"),
)
# Values the PIM writes for «no value», e.g. a gender of «None».
EMPTY_ATTRIBUTE_VALUES = ("", "none", "null", "-", "n/a")
TEXTILE_SIZE_ORDER = ("XXS", "XS", "S", "M", "L", "XL", "XXL", "2XL", "XXXL", "3XL", "4XL", "5XL", "6XL")


@dataclass
class ArticleText:
    # What the catalogue text of an article is built from (read from the head article and its first variants).
    name: str = ""
    title: str = ""
    packaging: str = ""
    origin: str = ""
    colours: list[str] = field(default_factory=list)
    materials: list[str] = field(default_factory=list)
    size: str = ""
    # Product-related attributes (PRODUCT_ATTRIBUTES) with a value: label and value.
    attributes: list[tuple[str, str]] = field(default_factory=list)
    # The shop description: the tools of a knife (Tim, 10.12.2026, R01: «Werkzeuge: Klinge, Schere, …», as many as the data names), the
    # small features for the details and the grammage (R02: «mit langen Tragegriffen», «140 g/m²»).
    description: str = ""


@dataclass
class ShopExport:
    index: ShopIndex
    texts: dict[str, ArticleText]
    records: int
    warnings: list[str]


def read_shop_export(product_file: Path, techniques_file: Path | None = None) -> ShopExport:
    warnings: list[str] = []
    techniques: dict[str, PrintTechnique] = {}
    discount_groups: dict[str, list[DiscountStep]] = {}
    suppliers: dict[str, SupplierFactors] = {}
    heads: dict[str, dict[str, Any]] = {}
    variants: dict[str, list[dict[str, Any]]] = {}
    records = 0
    with product_file.open("rb") as file:
        for record in ijson.items(file, "item", use_float=True):
            records += 1
            family = record.get("family") or ""
            if record.get("enabled") != 1:
                continue
            if family == TECHNIQUE_FAMILY:
                if technique := _json_technique(record):
                    techniques[technique.code] = technique
                continue
            if family == DISCOUNT_GROUP_FAMILY:
                if code := _text(record.get("vkrabattgruppe_code")):
                    discount_groups[code] = _discount_steps(record.get("vkrabattgruppe_staffel"))
                continue
            if family == SUPPLIER_FAMILY:
                if code := _text(record.get("supplierCode") or record.get("sku")):
                    suppliers[code] = SupplierFactors(
                        name=_text(record.get("supplier")),
                        article_factor=_number(record.get("lieferant_zuschlag_grundpreis")),
                        print_factor=_number(record.get("lieferant_zuschlag_print")),
                    )
                continue
            if not family.startswith(ARTICLE_FAMILY_PREFIX) or record.get("shop_article") != 1:
                continue
            if record.get("head_article") == 1:
                heads[record["sku"]] = _slim_head(record)
            elif record.get("head_articlenumber"):
                variants.setdefault(record["head_articlenumber"], []).append(_slim_variant(record))

    source_files = [product_file.name]
    # The CSV only adds what the JSON lacks: an export of articles only has no techniques, an older one no setup sales prices.
    if techniques_file is not None and techniques_file.is_file():
        from_csv = read_techniques(techniques_file)
        added = 0
        for code, technique in from_csv.items():
            known = techniques.get(code)
            if known is None:
                techniques[code] = technique
                added += 1
            elif not known.setup_sales and technique.setup_sales:
                techniques[code] = known.model_copy(update={"setup_sales": technique.setup_sales})
        if added or not techniques:
            source_files.append(techniques_file.name)
    index = ShopIndex(techniques=techniques, source_files=source_files, discount_groups=discount_groups, suppliers=suppliers)
    position_sets: dict[tuple, int] = {}
    texts: dict[str, ArticleText] = {}
    missing_techniques: Counter[str] = Counter()
    for sku, head in heads.items():
        members = [variant for variant in variants.get(sku, []) if variant["sales_tiers"]]
        if not members:
            continue
        shop_variants = []
        for variant in members:
            positions = []
            for position in variant["positions"]:
                if position.technique in techniques:
                    positions.append(position)
                else:
                    missing_techniques[position.technique] += 1
            key = tuple((p.position, p.technique, p.handling, p.handling_currency) for p in positions)
            if key not in position_sets:
                position_sets[key] = len(index.position_sets)
                index.position_sets.append(positions)
            shop_variants.append(
                ShopVariant(
                    sku=variant["sku"],
                    colour=variant["colour"],
                    colours=variant["colours"],
                    supplier_id=variant["supplier_id"],
                    order_number=variant["order_number"],
                    customs_tariff=variant["customs_tariff"],
                    sales_tiers=variant["sales_tiers"],
                    purchase_tiers=variant["purchase_tiers"],
                    position_set=position_sets[key],
                    article_factor=variant["article_factor"],
                    import_quota=variant["import_quota"],
                    fixed_sales_price=variant["fixed_sales_price"],
                    discount_group=variant["discount_group"],
                    purchase_discount=variant["purchase_discount"],
                    supplier_factor=variant["supplier_factor"],
                    stock=variant["stock"] if variant["stock_kept"] or (variant["stock_kept"] is None and head["stock_kept"]) else None,
                    stock_incoming=variant["stock_incoming"],
                    stock_incoming_date=variant["stock_incoming_date"],
                    weight_g=variant["weight_g"],
                    carton_quantity=variant["carton_quantity"],
                    carton_gross_kg=variant["carton_gross_kg"],
                    carton_size_cm=variant["carton_size_cm"],
                    co2_kg=variant["co2_kg"],
                )
            )
        price_counts = Counter(_tiers_key(variant.sales_tiers) for variant in shop_variants)
        main_prices = price_counts.most_common(1)[0][0]
        index.articles[sku] = ShopArticle(
            sku=sku,
            name=head["name"],
            title=head["title"],
            supplier_id=head["supplier_id"],
            family=head["family"],
            categories=head["categories"],
            origin=country_name(head["origin"] or next((v["origin"] for v in members if v["origin"]), "")),
            supplier_note=head["supplier_note"],
            article_note=head["article_note"] or next((v["article_note"] for v in members if v["article_note"]), ""),
            variants=shop_variants,
            main_variant=next(variant.sku for variant in shop_variants if _tiers_key(variant.sales_tiers) == main_prices),
            delivery_days=head["delivery_days"],
            transport_days=head["transport_days"],
            material_code=head["material_code"],
            transport_route=head["transport_route"],
            erp_supplier_number=head["erp_supplier_number"],
            compensated=head["compensated"],
            lead_times=head.get("lead_times", []),
        )
        texts[sku] = ArticleText(
            name=head["name"],
            title=head["title"],
            packaging=head["packaging"] or next((v["packaging"] for v in members if v["packaging"]), ""),
            origin=head["origin"] or next((v["origin"] for v in members if v["origin"]), ""),
            colours=list(dict.fromkeys(v["colour"] for v in members if v["colour"])),
            materials=list(dict.fromkeys(v["material"] for v in members if v["material"])),
            size=next((v["size"] for v in members if v["size"]), ""),
            attributes=_article_attributes([head, *members]),
            description=head["description"],
        )
    if missing_techniques:
        warnings.append(
            f"{len(missing_techniques)} Drucktechniken fehlen im Export, ihre Positionen sind nicht kalkulierbar: "
            + ", ".join(sorted(missing_techniques)[:10])
        )
    return ShopExport(index=index, texts=texts, records=records, warnings=warnings)


def read_techniques(techniques_file: Path) -> dict[str, PrintTechnique]:
    techniques = {}
    with techniques_file.open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file, delimiter=CSV_DELIMITER):
            code = (row.get("sku") or "").strip()
            if not code or row.get("enabled", "1").strip() == "0":
                continue
            label = (row.get("Artikelinfo_Drucktechnik") or row.get("designation") or code).strip()
            techniques[code] = PrintTechnique(
                code=code,
                label=label.removeprefix(TECHNIQUE_LABEL_PREFIX).strip(),
                technique=(row.get("drucktechnik_printTechnique") or "").strip(),
                colours=(row.get("drucktechnik_colors") or "").strip(),
                sales_tiers=_parse_tiers(row.get("drucktechnik_preise_sales") or "", "from", "price", "currency"),
                purchase_tiers=_parse_tiers(
                    row.get("drucktechnik_preise") or "", "drucktechnik_price_from", "drucktechnik_price_value", "drucktechnik_currency"
                ),
                setup_purchase=_number(row.get("drucktechnik_setupkosten")),
                setup_currency=(row.get("drucktechnik_setupkosten_currency") or "CHF").strip() or "CHF",
                setup_sales=_number(row.get("drucktechnik_setupkosten_sales")),
                supplier=(row.get("supplier") or "").strip(),
                erp_article=_erp_article(row.get(ERP_DESIGNATION_FIELD)),
            )
    return techniques


# A printing technique of the JSON export (family «drucktechnik»): the same fields as the CSV, the price tiers as lists.
def _json_technique(record: dict[str, Any]) -> PrintTechnique | None:
    code = _text(record.get("sku"))
    if not code:
        return None
    label = _text(record.get("Artikelinfo_Drucktechnik")) or _text(record.get("designation")) or code
    purchase = [
        {
            "from": item.get("drucktechnik_price_from"),
            "price": item.get("drucktechnik_price_value"),
            "currency": item.get("drucktechnik_currency"),
        }
        for item in record.get("drucktechnik_preise") or []
        if isinstance(item, dict)
    ]
    lead_times = _lead_times(record.get("lieferzeit_drucktechnik"), "ab", "tage")
    return PrintTechnique(
        code=code,
        label=label.removeprefix(TECHNIQUE_LABEL_PREFIX).strip(),
        technique=_text(record.get("drucktechnik_printTechnique")),
        colours=_text(record.get("drucktechnik_colors")),
        sales_tiers=_json_tiers(record.get("drucktechnik_preise_sales")),
        purchase_tiers=_json_tiers(purchase),
        setup_purchase=_number(record.get("drucktechnik_setupkosten")),
        setup_currency=_text(record.get("drucktechnik_setupkosten_currency")) or "CHF",
        setup_sales=_number(record.get("drucktechnik_setupkosten_sales")),
        supplier=_text(record.get("supplier")),
        lead_times=lead_times,
        erp_article=_erp_article(record.get(ERP_DESIGNATION_FIELD)),
    )


# Working days from a quantity on, as the export lists them (print techniques: «ab»/«tage», articles: «from»/«days»).
def _lead_times(items: Any, from_key: str, days_key: str) -> list[LeadTime]:
    return sorted(
        (
            LeadTime(from_quantity=_number(item.get(from_key)), days=_number(item.get(days_key)))
            for item in items or []
            if isinstance(item, dict) and item.get(days_key) not in (None, "")
        ),
        key=lambda lead_time: lead_time.from_quantity,
    )


# The technique's ERP designation is its article number when it is a single code like «<supplier>_s1_sd_2»; a text such as «<supplier>·Prägung»
# only describes it.
def _erp_article(value: Any) -> str:
    text = _text(value)
    return text if ERP_ARTICLE_PATTERN.fullmatch(text) else ""


def _discount_steps(items: Any) -> list[DiscountStep]:
    steps = [
        DiscountStep(from_value=_number(item.get("from")), percent=_number(item.get("discount")))
        for item in items or []
        if isinstance(item, dict) and item.get("from") not in (None, "")
    ]
    return sorted(steps, key=lambda step: step.from_value)


# "from=>1&price=>393.75&currency=>CHF|from=>10&price=>39.38&currency=>CHF"
def _parse_tiers(text: str, from_key: str, price_key: str, currency_key: str) -> list[PriceTier]:
    tiers = []
    for part in text.split("|"):
        values = dict(item.split("=>", 1) for item in part.split("&") if "=>" in item)
        if from_key in values and price_key in values:
            tiers.append(
                PriceTier(
                    from_quantity=_number(values[from_key]), price=_number(values[price_key]), currency=values.get(currency_key) or "CHF"
                )
            )
    return sorted(tiers, key=lambda tier: tier.from_quantity)


def _json_tiers(items: Any) -> list[PriceTier]:
    tiers = []
    for item in items or []:
        if not isinstance(item, dict) or item.get("from") in (None, "") or item.get("price") in (None, ""):
            continue
        tiers.append(PriceTier(from_quantity=_number(item["from"]), price=_number(item["price"]), currency=item.get("currency") or "CHF"))
    return sorted(tiers, key=lambda tier: tier.from_quantity)


def _slim_head(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "description": _text(record.get(f"description_bb{LANGUAGE_SUFFIX}")),
        "name": _text(record.get(f"name_bb{LANGUAGE_SUFFIX}")),
        "title": _text(record.get(f"titel_kurz{LANGUAGE_SUFFIX}")),
        "supplier_id": _text(record.get("supplier_id")),
        "family": _text(record.get("family")),
        "categories": [category for category in _text(record.get("categories")).split(",") if category],
        "packaging": _text(record.get(f"packaging{LANGUAGE_SUFFIX}")),
        "origin": _text(record.get(f"countryOfOrigin{LANGUAGE_SUFFIX}")),
        "supplier_note": _text(record.get("memo_pkonf")),
        "article_note": _text(record.get("memo_artikelnotiz")),
        "attributes": _attribute_values(record),
        "delivery_days": _optional_number(record.get("lieferfrist_min")),
        "transport_days": _optional_number(record.get("laufzeit_transport")),
        "material_code": _text(record.get("materialcode_bb")),
        "transport_route": _text(record.get("transport_route")),
        "erp_supplier_number": _text(record.get("lieferantennr_enventa")),
        "compensated": record.get("already_compensated") == 1,
        "stock_kept": record.get("lagerverwaltung") == 1,
        "lead_times": _lead_times(record.get("lieferfristen"), "from", "days"),
    }


def _slim_variant(record: dict[str, Any]) -> dict[str, Any]:
    positions = [
        PrintPosition(
            position=_text(position.get("position")),
            technique=_text(position.get("drucktechnik")),
            handling=_number(position.get("handling")),
            handling_currency=_text(position.get("handling_currency")) or "EUR",
        )
        for position in record.get(f"printpositions{LANGUAGE_SUFFIX}") or []
        if isinstance(position, dict) and position.get("drucktechnik") and not position.get("inactive")
    ]
    return {
        "sku": record["sku"],
        "colour": _capitalise(_text(record.get(f"filter_color_original{LANGUAGE_SUFFIX}"))),
        "colours": list(
            dict.fromkeys(
                colour
                for suffix in COLOUR_SUFFIXES
                if (colour := _capitalise(_text(record.get(f"filter_color_original{suffix}{LANGUAGE_SUFFIX}"))))
            )
        ),
        "material": _text(record.get(f"filter_material_original{LANGUAGE_SUFFIX}")),
        "supplier_id": _text(record.get("supplier_id")),
        "sales_tiers": _json_tiers(record.get("prices_sales")),
        "purchase_tiers": _json_tiers(record.get("prices_purchase")),
        "positions": positions,
        "packaging": _text(record.get(f"packaging{LANGUAGE_SUFFIX}")),
        "origin": _text(record.get(f"countryOfOrigin{LANGUAGE_SUFFIX}")),
        "size": _size(record),
        "order_number": _text(record.get("bestellnummer")),
        "customs_tariff": _text(record.get("warencode")),
        "article_note": _text(record.get("memo_artikelnotiz")),
        "article_factor": _number(record.get("einkaufspreis_afaktor")) or 1.0,
        "import_quota": _number(record.get("einkaufspreis_iq")) or 1.0,
        "fixed_sales_price": _number(record.get("prices_sales_manual")) > 0,
        "discount_group": _text(record.get("vkrabattgruppe_code")),
        "purchase_discount": _number(record.get("custom_product_einkaufsabschlag") or record.get("einkaufsabschlag")),
        "attributes": _attribute_values(record),
        "supplier_factor": _number(record.get("lieferant_zuschlag_grundpreis")),
        # None: the variant does not say, its head article does.
        "stock_kept": None if record.get("lagerverwaltung") is None else record.get("lagerverwaltung") == 1,
        "stock": _optional_number(record.get("stock")),
        "stock_incoming": _optional_number(record.get("stock_incoming")) or None,
        "stock_incoming_date": _iso_date(record.get("stock_incoming_date")),
        "weight_g": _measure(record, "weight", {"KILOGRAM": 1000.0, "GRAM": 1.0}),
        "carton_quantity": _optional_number(record.get("qtyPerCarton")) or None,
        "carton_gross_kg": _measure(record, "grossWeight", {"GRAM": 0.001, "KILOGRAM": 1.0}),
        "carton_size_cm": _carton_size(record),
        "co2_kg": _optional_number(record.get("ecoscore_climate_impact_kgco2")),
    }


# A value with its unit («weight», «weight-unit»), in the unit whose factor is 1; None without a positive value.
def _measure(record: dict[str, Any], key: str, factors: dict[str, float]) -> float | None:
    value = _optional_number(record.get(key))
    if not value or value <= 0:
        return None
    return value * factors.get(_text(record.get(f"{key}-unit")).upper(), 1.0)


# The outer size of the export carton in cm (length, width, height); empty unless all three are known.
def _carton_size(record: dict[str, Any]) -> list[float]:
    sides = [
        _measure(record, key, {"MILLIMETER": 0.1, "CENTIMETER": 1.0, "METER": 100.0})
        for key in ("exportLength", "exportWidth", "exportHeight")
    ]
    return [side for side in sides if side is not None] if all(side is not None for side in sides) else []


# "2027-01-27", "20241220" or "2024-11-21T00:00:00Z" -> "2027-01-27"; "" if it is none of these.
def _iso_date(value: Any) -> str:
    text = _text(value)
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        return text[:10]
    if len(text) == 8 and text.isdigit():
        return f"{text[:4]}-{text[4:6]}-{text[6:]}"
    return ""


# "18,5 x 9,5 x 4,5 cm" from length, width and height, or "Ø 7 cm" from the diameter, in cm with a decimal comma as bb writes sizes.
def _size(record: dict[str, Any]) -> str:
    def centimetres(key: str) -> float | None:
        value = record.get(key)
        if value in (None, ""):
            return None
        number = _number(value)
        unit = _text(record.get(f"{key}-unit")).upper()
        factor = {"MILLIMETER": 0.1, "METER": 100.0}.get(unit, 1.0)
        return number * factor if number > 0 else None

    def format_cm(value: float) -> str:
        return f"{value:.2f}".rstrip("0").rstrip(".").replace(".", ",")

    sides = [value for value in (centimetres("length"), centimetres("width"), centimetres("height")) if value is not None]
    if sides:
        return " x ".join(format_cm(side) for side in sides) + " cm"
    if (diameter := centimetres("diameter")) is not None:
        return f"Ø {format_cm(diameter)} cm"
    return ""


# The values of the product-related attributes a record has, by label; several values of one field («~») stay apart.
def _attribute_values(record: dict[str, Any]) -> dict[str, list[str]]:
    values: dict[str, list[str]] = {}
    for label, key, kind in PRODUCT_ATTRIBUTES:
        raw = _text(record.get(key)).strip('"').strip()
        if raw.casefold() in EMPTY_ATTRIBUTE_VALUES:
            continue
        if kind == "flag":
            found = ["Ja"] if raw in ("1", "1.0", "true", "True") else []
        elif kind == "number":
            found = [_decimal(raw)]
        else:
            found = [part.strip() for part in raw.split("~") if part.strip().casefold() not in EMPTY_ATTRIBUTE_VALUES]
        if found:
            values[label] = found
    return values


# The attribute lines of an article from its head and variants: the values of all of them, textile sizes as a span («XS – 2XL»).
def _article_attributes(records: list[dict[str, Any]]) -> list[tuple[str, str]]:
    lines = []
    for label, _, kind in PRODUCT_ATTRIBUTES:
        values = list(dict.fromkeys(value for record in records for value in record.get("attributes", {}).get(label, [])))
        if not values:
            continue
        if kind == "sizes":
            known = sorted(
                (value for value in values if value.upper() in TEXTILE_SIZE_ORDER), key=lambda v: TEXTILE_SIZE_ORDER.index(v.upper())
            )
            if len(known) == len(values) and len(known) > 1:
                values = [f"{known[0].upper()} – {known[-1].upper()}"]
        lines.append((label, " / ".join(values)))
    return lines


# "3.0000" -> "3", "0.65" -> "0,65", "0.22 cm" -> "0,22"; other text stays.
def _decimal(text: str) -> str:
    number = text.removesuffix("cm").strip()
    try:
        return f"{float(number.replace(',', '.')):g}".replace(".", ",")
    except ValueError:
        return text


def _tiers_key(tiers: list[PriceTier]) -> tuple:
    return tuple((tier.from_quantity, tier.price) for tier in tiers)


def _optional_number(value: Any) -> float | None:
    return None if value in (None, "") else _number(value)


def _number(value: Any) -> float:
    if value in (None, ""):
        return 0.0
    try:
        return float(str(value).replace("'", "").replace(",", "."))
    except ValueError:
        return 0.0


# The export names countries in several ways ("CN", "CHN", "CHINA", "China"); codes and capitals become the German name.
_COUNTRY_NAMES = {
    "CN": "China",
    "CHN": "China",
    "DE": "Deutschland",
    "DEU": "Deutschland",
    "CH": "Schweiz",
    "CHE": "Schweiz",
    "BD": "Bangladesch",
    "BGD": "Bangladesch",
    "BANGLADESH": "Bangladesch",
    "IN": "Indien",
    "IND": "Indien",
    "PL": "Polen",
    "NL": "Niederlande",
    "PK": "Pakistan",
    "VN": "Vietnam",
    "VNM": "Vietnam",
    "PT": "Portugal",
    "PRT": "Portugal",
    "IT": "Italien",
    "BG": "Bulgarien",
    "TH": "Thailand",
    "THA": "Thailand",
    "CZ": "Tschechien",
    "BE": "Belgien",
    "ES": "Spanien",
    "ESP": "Spanien",
    "TW": "Taiwan",
    "TR": "Türkei",
    "HR": "Kroatien",
    "KAMBODIA": "Kambodscha",
    "GROSSBRITANNIEN": "Grossbritannien",
    "GROßBRITANNIEN": "Grossbritannien",
    "USA": "USA",
}


def country_name(text: str) -> str:
    name = text.strip()
    if name.upper() in _COUNTRY_NAMES:
        return _COUNTRY_NAMES[name.upper()]
    if name.isupper():
        return name.capitalize()
    return name.replace("Bangladesh", "Bangladesch")


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _capitalise(text: str) -> str:
    return text[:1].upper() + text[1:]
