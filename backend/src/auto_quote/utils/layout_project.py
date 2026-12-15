import json
import re
from pathlib import Path

from pydantic import BaseModel


# The project for layout proposals (Tim, 15.12.2026): one click makes a JSON file the salesperson drops into an AI assistant that is
# connected to the CRM and creates the project there. The instruction to the assistant and the CRM's fields are the company's own and
# live only in a local template, a JSON file whose texts hold placeholders such as {customer}.
#
# A text that is nothing but one placeholder takes the value as it is (a list stays a list); an empty value is null in the file. The
# entries below REQUIRED_KEY must not be empty.
REQUIRED_KEY = "pflichtfelder"
_PLACEHOLDER = re.compile(r"\{(\w+)\}")
# A Pantone or HKS number the customer names: «PMS 186 C», «Pantone 2945», «HKS 41 K».
_SPOT_COLOUR = re.compile(r"\b(Pantone|PMS|HKS)[\s:]*(\d{1,4}(?:\s?[CUKN])?)\b", re.IGNORECASE)


class LayoutTemplateError(Exception):
    pass


# An article to lay out; the same article in several quantities is one, with all its quantities.
class LayoutArticle(BaseModel):
    article: str
    number: str
    supplier_number: str = ""
    colours: str
    finishing: str
    quantities: list[str]
    link: str = ""


def read_layout_template(file: Path) -> dict:
    try:
        template = json.loads(file.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        raise LayoutTemplateError(str(e)) from e
    if not isinstance(template, dict):
        raise LayoutTemplateError("no JSON object")
    unknown = template.get(REQUIRED_KEY, {})
    if not isinstance(unknown, dict):
        raise LayoutTemplateError(f"«{REQUIRED_KEY}» is no JSON object")
    return template


# The filled template and the names of required fields that stay empty.
def fill_layout_template(template: dict, values: dict[str, object]) -> tuple[dict, list[str]]:
    filled = {key: _fill(value, values) for key, value in template.items()}
    missing = [name for name, value in filled.get(REQUIRED_KEY, {}).items() if value is None]
    return filled, missing


def _fill(value: object, values: dict[str, object]) -> object:
    if isinstance(value, dict):
        return {key: _fill(item, values) for key, item in value.items()}
    if isinstance(value, list):
        return [_fill(item, values) for item in value]
    if not isinstance(value, str):
        return value
    whole = _PLACEHOLDER.fullmatch(value.strip())
    if whole is not None:
        return _value(whole.group(1), values) or None
    return _PLACEHOLDER.sub(lambda match: str(_value(match.group(1), values) or ""), value)


def _value(name: str, values: dict[str, object]) -> object:
    if name not in values:
        raise LayoutTemplateError(f"unknown placeholder {{{name}}}")
    return values[name]


def spot_colours(texts: list[str]) -> list[str]:
    found = (
        f"{'HKS' if name.upper() == 'HKS' else 'PMS'} {number.upper()}" for text in texts for name, number in _SPOT_COLOUR.findall(text)
    )
    return list(dict.fromkeys(found))


# One value per article for a field with a single line: the text itself when all share it, else numbered as the articles are.
def per_article(texts: list[str]) -> str:
    if len(set(texts)) <= 1:
        return texts[0] if texts else ""
    return "; ".join(f"{index}) {text or 'offen'}" for index, text in enumerate(texts, 1))


# The articles' names as the name of the project, shortened to what the CRM takes.
def project_name(names: list[str], limit: int) -> str:
    name = " & ".join(dict.fromkeys(names))
    return name if len(name) <= limit else name[: limit - 1].rstrip(" &,") + "…"
