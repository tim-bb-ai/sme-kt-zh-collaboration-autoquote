import html
import re
from html.parser import HTMLParser


# The customer's formatted mail for the quotation below the reply. It is built anew from what a text needs: words, tables, lists and
# their look. Scripts, forms, frames and everything Outlook would load from another machine stay out, however it is hidden.
_TAGS = frozenset(
    "a abbr address b big blockquote br center cite code col colgroup dd del div dl dt em font h1 h2 h3 h4 h5 h6 hr i ins li o:p ol p pre "
    "s small span strike strong sub sup table tbody td tfoot th thead tr tt u ul".split()
)
_VOID_TAGS = frozenset(("br", "col", "hr"))
_ATTRIBUTES = frozenset(
    "align bgcolor border bordercolor cellpadding cellspacing class clear color colspan dir face height lang noshade nowrap rowspan size "
    "start style type valign width".split()
)
# Left out together with what stands inside them.
_LEFT_OUT = frozenset(
    "applet audio canvas embed frameset head iframe math noscript object script select svg template textarea title v:group v:rect v:shape "
    "v:shapetype video xml".split()
)
_LINK = re.compile(r"(?:https?|mailto|tel):", re.IGNORECASE)
_UNSAFE_STYLE = re.compile(r"url\s*\(|image-set|@import|expression|behaviou?r|javascript|-moz-binding|src\s*:|<|>", re.IGNORECASE)
_STYLE_PIECES = re.compile(r"([;{}])")
_STYLE_ESCAPE = re.compile(r"\\(?:([0-9a-fA-F]{1,6})\s?|(.))", re.DOTALL)
_STYLE_MARKS = re.compile(r"<!--|-->")


# The style sheet and the content of the mail; ("", "") when nothing readable is left.
def safe_mail_html(document: str) -> tuple[str, str]:
    builder = _Builder()
    builder.feed(document)
    builder.close()
    content = "".join(builder.parts).strip()
    styles = "".join(f"<style>{css}</style>" for css in map(_safe_style, builder.styles) if css.strip())
    return styles, f"<div>{content}</div>" if content else ""


class _Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.parts: list[str] = []
        self.styles: list[str] = []
        self._in_style = False
        self._left_out = ""
        self._depth = 0

    def handle_starttag(self, tag, attrs):
        if tag == "style":
            self._in_style = True
        elif self._left_out:
            self._depth += tag == self._left_out
        elif tag in _LEFT_OUT:
            self._left_out, self._depth = tag, 1
        elif tag in _TAGS:
            self.parts.append(f"<{tag}{''.join(_attributes(tag, attrs))}>")

    def handle_startendtag(self, tag, attrs):
        if not self._left_out and tag in _TAGS:
            self.parts.append(f"<{tag}{''.join(_attributes(tag, attrs))}>" + ("" if tag in _VOID_TAGS else f"</{tag}>"))

    def handle_endtag(self, tag):
        if tag == "style":
            self._in_style = False
        elif self._left_out:
            self._depth -= tag == self._left_out
            if self._depth == 0:
                self._left_out = ""
        elif tag in _TAGS and tag not in _VOID_TAGS:
            self.parts.append(f"</{tag}>")

    def handle_data(self, data):
        if self._in_style:
            self.styles.append(data)
        elif not self._left_out:
            self.parts.append(html.escape(data, quote=False))

    def handle_entityref(self, name):
        if not self._left_out:
            self.parts.append(f"&{name};")

    def handle_charref(self, name):
        if not self._left_out:
            self.parts.append(f"&#{name};")


def _attributes(tag: str, attrs: list[tuple[str, str | None]]) -> list[str]:
    kept = []
    for name, value in attrs:
        value = value or ""
        if name == "style":
            value = _safe_style(value)
        elif name == "href" and tag == "a":
            value = value.strip() if _LINK.match(value.strip()) else ""
        elif name not in _ATTRIBUTES:
            continue
        if value or name in ("nowrap", "noshade"):
            kept.append(f' {name}="{html.escape(value)}"')
    return kept


# Style rules without the ones that load something or run code. Written escapes are read first, so they hide nothing.
def _safe_style(css: str) -> str:
    pieces = _STYLE_PIECES.split(css)
    return "".join(piece for piece in pieces if not _UNSAFE_STYLE.search(_STYLE_ESCAPE.sub(_unescaped, _STYLE_MARKS.sub("", piece))))


def _unescaped(match: re.Match) -> str:
    if match.group(1) is None:
        return match.group(2)
    code = int(match.group(1), 16)
    return chr(code) if 0 < code < 0x110000 else ""
