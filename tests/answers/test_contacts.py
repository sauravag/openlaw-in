"""The vetted contacts the practical guidance may point people to."""

from __future__ import annotations

from urllib.parse import urlparse

from openlaw.answers.contacts import CONTACTS, contacts_for
from openlaw.answers.escalation import helpline_for

PLAN_KEYS = {
    "emergency", "legal_aid", "women_helpline", "mental_health",
    "cyber_crime", "elder_helpline", "child_helpline",
}


def test_exactly_the_planned_contacts_exist() -> None:
    assert set(CONTACTS) == PLAN_KEYS


def test_every_contact_can_be_reached() -> None:
    for contact in CONTACTS.values():
        assert contact.phone or contact.url, contact.key


def test_every_contact_was_checked_against_an_official_government_page() -> None:
    for contact in CONTACTS.values():
        source = urlparse(contact.source_url)
        assert source.scheme == "https", contact.key
        assert source.hostname.endswith((".gov.in", ".nic.in")), contact.key


def test_each_key_matches_its_contact() -> None:
    for key, contact in CONTACTS.items():
        assert contact.key == key


def test_phone_labels_match_the_crisis_helpline_labels() -> None:
    for contact in CONTACTS.values():
        if contact.phone:
            assert contact.label == helpline_for(contact.phone, "en").label
            assert contact.label_hi == helpline_for(contact.phone, "hi").label


def test_the_cyber_crime_contact_has_the_helpline_and_the_portal() -> None:
    assert CONTACTS["cyber_crime"].phone == "1930"
    assert CONTACTS["cyber_crime"].url == "https://cybercrime.gov.in"


def test_contacts_for_drops_unknown_keys_and_repeats_keeping_order() -> None:
    found = contacts_for(["cyber_crime", "nope", "legal_aid", "cyber_crime"])

    assert [c.key for c in found] == ["cyber_crime", "legal_aid"]
