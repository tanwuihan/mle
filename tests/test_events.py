import json
from datetime import UTC, datetime

import pytest

from recommender.events import InvalidEvent, parse_event


def event_body(**overrides) -> bytes:
    return json.dumps({
        "type": "company-upserted",
        "registrationNumber": " syn-000123 ",
        "updatedAt": "2026-08-14T09:00:00+08:00",
        "data": {
            "companyName": " Kedai Kopi ",
            "natureOfBusiness": "  ",
            "state": "KUALA LUMPUR",
            "industry": "Food & Beverage",
        },
        **overrides,
    }).encode()


@pytest.mark.parametrize("wire_timestamp", [
    "2026-08-14T09:00:00+08:00",
    "2026-08-14T01:00:00Z",
    "2026-08-14T09:00:00",
    1786669200000,
])
def test_normalizes_event(wire_timestamp):
    event = parse_event(event_body(updatedAt=wire_timestamp, source="partner-api"))
    assert event.registration_number == "SYN-000123"
    assert event.updated_at == datetime(2026, 8, 14, 1, tzinfo=UTC)
    assert event.details.name == "Kedai Kopi"
    assert event.details.state == "Kuala Lumpur"
    assert event.details.description is None
    assert event.details.embedding_input() == ("industry", "Food & Beverage")


def test_missing_description_and_industry_use_name():
    event = parse_event(event_body(data={"companyName": "Kedai Kopi"}))
    assert event.details.embedding_input() == ("company_name", "Kedai Kopi")


def test_strike_off_requires_no_details():
    assert parse_event(event_body(type="company-struck-off", data=None)).details is None


@pytest.mark.parametrize("body", [
    b"{oops",
    b"null",
    b"\xff",
    event_body(registrationNumber=123),
    event_body(updatedAt=None),
    event_body(updatedAt=True),
    event_body(updatedAt="2026-08-14"),
    event_body(type="company-renamed"),
    event_body(data="companyName=invalid"),
    event_body(data={"companyName": "", "natureOfBusiness": "Coffee"}),
    event_body(data={"companyName": "Coffee", "state": {"id": 1}}),
])
def test_rejects_malformed_events(body):
    with pytest.raises(InvalidEvent):
        parse_event(body)
