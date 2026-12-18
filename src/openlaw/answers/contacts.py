"""The vetted contacts practical guidance may point a person to.

The guidance model never writes a phone number, URL or email: it names
contacts by key (`openlaw.answers.guidance`), the guard drops any key not
listed here (`openlaw.answers.guidance_guard`), and the API renders the
number and link from this table. So a number shown beside guidance is always
one a person checked against `source_url`, never one a model produced.

Phone labels come from `openlaw.answers.escalation._HELPLINE_LABELS` via
`helpline_for`, so a number is labelled the same way wherever it appears.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

from pydantic import BaseModel, ConfigDict

from openlaw.answers.escalation import NALSA_HELPLINE, helpline_for

#: When 1930 and 14567 were checked against their official pages. The other
#: numbers were already cited by the crisis responses; their `source_url`
#: records each programme's official site.
_VERIFIED_ON = date(2026, 12, 18)


class Contact(BaseModel):
    """One place a person can turn to, with the page that vouches for it."""

    model_config = ConfigDict(frozen=True)

    key: str
    label: str
    label_hi: str
    phone: str | None = None
    url: str | None = None
    source_url: str
    verified_on: date = _VERIFIED_ON


def _phone_contact(key: str, phone: str, source_url: str, url: str | None = None) -> Contact:
    return Contact(
        key=key,
        label=helpline_for(phone, "en").label,
        label_hi=helpline_for(phone, "hi").label,
        phone=phone,
        url=url,
        source_url=source_url,
    )


CONTACTS: dict[str, Contact] = {
    contact.key: contact
    for contact in (
        _phone_contact("emergency", "112", "https://112.gov.in"),
        _phone_contact("legal_aid", NALSA_HELPLINE, "https://nalsa.gov.in"),
        _phone_contact("women_helpline", "181", "https://wcd.gov.in"),
        _phone_contact("mental_health", "14416", "https://telemanas.mohfw.gov.in"),
        _phone_contact(
            "cyber_crime",
            "1930",
            "https://i4c.mha.gov.in/ncrp.aspx",
            url="https://cybercrime.gov.in",
        ),
        _phone_contact(
            "elder_helpline", "14567", "https://www.dosje.gov.in/schemes-and-services/elderline/"
        ),
        _phone_contact("child_helpline", "1098", "https://wcd.gov.in"),
    )
}


def contacts_for(keys: Iterable[str]) -> tuple[Contact, ...]:
    """The contacts named by `keys`, in order; unknown keys and repeats dropped."""
    seen: set[str] = set()
    found: list[Contact] = []
    for key in keys:
        if key in CONTACTS and key not in seen:
            seen.add(key)
            found.append(CONTACTS[key])
    return tuple(found)
