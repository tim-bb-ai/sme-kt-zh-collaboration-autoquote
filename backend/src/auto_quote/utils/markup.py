import re


# Taking elements and tags out of a web page or mail. Each step passes over the text once, also when elements are opened many times
# and never closed.


# The elements with everything inside them; an element that is never closed stays.
def drop_elements(text: str, names: tuple[str, ...], replacement: str = "") -> str:
    opening = re.compile(rf"<({'|'.join(names)})\b", re.IGNORECASE)
    closing = {name: re.compile(rf"</{name}>", re.IGNORECASE) for name in names}
    parts, last, position = [], 0, 0
    while closing and (start := opening.search(text, position)):
        name = start.group(1).lower()
        end = closing[name].search(text, start.end()) if name in closing else None
        if end is None:
            closing.pop(name, None)
            position = start.end()
            continue
        parts += [text[last : start.start()], replacement]
        last = position = end.end()
    return "".join([*parts, text[last:]])


def drop_tags(text: str, replacement: str = "") -> str:
    end = text.rfind(">") + 1
    return re.sub(r"<[^>]+>", lambda match: replacement, text[:end]) + text[end:]
