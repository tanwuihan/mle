"""Validate the registry wire format before touching company state."""

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from typing import Literal

REGISTRATION_PATTERN = re.compile(r"SYN-[0-9]{6}", re.ASCII | re.IGNORECASE)
ISO_DATETIME_PREFIX = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}[T ]")
MALAYSIA_TIME = timezone(timedelta(hours=8))
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

EmbeddingBasis = Literal["description", "industry", "company_name"]


class InvalidEvent(ValueError):
    """A permanent problem with an individual message."""


@dataclass(frozen=True)
class CompanyDetails:
    name: str
    description: str | None
    state: str | None
    industry: str | None

    def embedding_input(self) -> tuple[EmbeddingBasis, str]:
        if self.description:
            return "description", self.description
        if self.industry:
            return "industry", self.industry
        return "company_name", self.name


@dataclass(frozen=True)
class CompanyEvent:
    registration_number: str
    updated_at: datetime
    details: CompanyDetails | None  # None marks a strike-off.


def normalize_registration(value: object) -> str:
    if not isinstance(value, str) or not REGISTRATION_PATTERN.fullmatch(value.strip()):
        raise InvalidEvent("registrationNumber must match SYN- followed by six digits")
    return value.strip().upper()


def source_timestamp(value: object) -> datetime:
    try:
        if type(value) is int:
            return EPOCH + timedelta(milliseconds=value)
        if isinstance(value, str) and ISO_DATETIME_PREFIX.match(value):
            timestamp = datetime.fromisoformat(value)
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=MALAYSIA_TIME)
            return timestamp.astimezone(UTC)
    except (ValueError, OverflowError):
        pass
    raise InvalidEvent("updatedAt must be an ISO datetime or integer epoch milliseconds")


def optional_text(data: dict, key: str) -> str | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or "\x00" in value:
        raise InvalidEvent(f"{key} must be valid text or null")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise InvalidEvent(f"{key} must be valid UTF-8 text") from exc
    return value.strip() or None


def parse_event(body: bytes) -> CompanyEvent:
    try:
        payload = json.loads(body.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise InvalidEvent("invalid JSON") from exc
    if not isinstance(payload, dict):
        raise InvalidEvent("event must be a JSON object")

    registration = normalize_registration(payload.get("registrationNumber"))
    updated_at = source_timestamp(payload.get("updatedAt"))
    event_type = payload.get("type")
    if event_type == "company-struck-off":
        return CompanyEvent(registration, updated_at, None)
    if event_type != "company-upserted":
        raise InvalidEvent("unsupported event type")

    data = payload.get("data")
    if not isinstance(data, dict):
        raise InvalidEvent("upsert data must be a JSON object")
    name = optional_text(data, "companyName")
    if not name:
        raise InvalidEvent("companyName is required for upserts")
    state = optional_text(data, "state")
    return CompanyEvent(
        registration,
        updated_at,
        CompanyDetails(
            name=name,
            description=optional_text(data, "natureOfBusiness"),
            state=state.title() if state else None,
            industry=optional_text(data, "industry"),
        ),
    )
