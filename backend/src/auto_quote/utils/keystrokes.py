import re


# The robot types the texts of a handover into the ERP. Written the way robots note keys, a customer's text could press one of them:
# «[k(enter)]», «[d(ctrl)]», «[u(alt)]», «{Enter}». A tab would jump to the next field. Such marks lose their meaning here, the text
# itself stays readable.
_KEY_MARK = re.compile(r"\[(?=\s*[kdu]\s*\()", re.IGNORECASE)
_KEY_NAME = re.compile(r"\{([A-Za-z]+\d{0,2}(?:\s+\d+)?)\}")
_CONTROL = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\u2028\u2029]")


# All texts of a handover, however deep they lie.
def typed_safely(value):
    if isinstance(value, dict):
        return {key: typed_safely(item) for key, item in value.items()}
    if isinstance(value, list):
        return [typed_safely(item) for item in value]
    return without_keystrokes(value) if isinstance(value, str) else value


def without_keystrokes(text: str) -> str:
    text = _CONTROL.sub(" ", text.replace("\r\n", "\n"))
    return _KEY_NAME.sub(r"(\1)", _KEY_MARK.sub("(", text))
