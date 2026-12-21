import html
import re


_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


# A person's details for the mail templates: {{name}}, {{first_name}}, {{function}}, {{phone}}, {{phone_link}} (digits only, for the
# tel: link) and {{email}}.
def person_details(name: str, function: str, phone: str, email: str) -> dict[str, str]:
    return {
        "name": name.strip(),
        "first_name": name.split()[0] if name.strip() else "",
        "function": function,
        "phone": phone,
        "phone_link": re.sub(r"[^\d+]", "", phone),
        "email": email,
    }


# A placeholder without a value goes away.
def fill_placeholders(text: str, details: dict[str, str]) -> str:
    return _PLACEHOLDER.sub(lambda match: details.get(match.group(1), ""), text)


def fill_html_placeholders(text: str, details: dict[str, str]) -> str:
    return _PLACEHOLDER.sub(lambda match: html.escape(details.get(match.group(1), "")), text)
