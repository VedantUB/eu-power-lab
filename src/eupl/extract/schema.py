"""The frozen Part B output schema (v1, 2026-12-15) and a strict parser for model answers.

One schema serves every source: an item either reports no event, or one or more events with
the same eight fields the hand labels and the UMM structured fields use. Null always means
"not stated in the text". The schema is frozen before the first extraction run, so the
gold set and the metrics cannot drift towards what a model happens to output.
"""

from __future__ import annotations

import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

SCHEMA_VERSION = "schema_v1"
EVENT_TYPES = ["unplanned_outage", "planned_maintenance", "closure_or_reserve",
               "grid_or_interconnector", "market_event", "other"]  # fmt: skip
FUELS = ["lignite", "hard_coal", "gas", "oil", "nuclear", "hydro", "pumped_storage",
         "wind_onshore", "wind_offshore", "solar", "battery", "biomass_waste", "other",
         "unknown"]  # fmt: skip
PLANNED = ["planned", "unplanned", "unknown"]
# A date, or a date and a time to the minute (local time, as the text states it).
WHEN = re.compile(r"^\d{4}-\d{2}-\d{2}( \d{2}:\d{2})?$")

EventType = Literal[tuple(EVENT_TYPES)]
Fuel = Literal[tuple(FUELS)]
Planned = Literal[tuple(PLANNED)]


class Event(BaseModel):
    """One event. Every field may be null: null means the text does not state it."""

    # extra="forbid": an answer with invented keys is a schema violation, not silently kept.
    model_config = ConfigDict(extra="forbid")

    event_type: EventType | None = None
    asset: str | None = None
    fuel: Fuel | None = None
    capacity_mw: float | None = None  # capacity lost (unavailable), not capacity remaining
    start: str | None = None
    end: str | None = None
    planned: Planned | None = None
    cause: str | None = None

    @field_validator("start", "end")
    @classmethod
    def _when(cls, v: str | None) -> str | None:
        """Accept only YYYY-MM-DD or YYYY-MM-DD HH:MM, so dates compare as plain strings."""
        if v is not None and not WHEN.match(v):
            raise ValueError("date must be YYYY-MM-DD or YYYY-MM-DD HH:MM")
        return v


class Extraction(BaseModel):
    """A model's whole answer for one text."""

    model_config = ConfigDict(extra="forbid")

    has_event: bool
    events: list[Event]


def parse_answer(text: str) -> tuple[Extraction | None, str | None]:
    """Parse a model answer into an ``Extraction``.

    Returns ``(extraction, None)`` on success and ``(None, error_kind)`` otherwise, where
    ``error_kind`` is ``"no_json"`` or ``"schema"``. Only the kind is returned, never the
    text: an answer can echo names from the source.
    """
    # Models often wrap JSON in a ```json fence; take the outermost {...} block.
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        return None, "no_json"
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None, "no_json"
    try:
        ex = Extraction.model_validate(data)
    except ValidationError:
        return None, "schema"
    # "unknown" is how a model says "not stated" for an enum; store it as null so that
    # unknown and null count the same in every metric.
    for ev in ex.events:
        if ev.fuel == "unknown":
            ev.fuel = None
        if ev.planned == "unknown":
            ev.planned = None
    return ex, None


def schema_text() -> str:
    """Return the schema as the prompt shows it: field names and allowed values."""
    return (
        '{"has_event": true|false, "events": [{"event_type": one of '
        + json.dumps(EVENT_TYPES) + ', "asset": string, "fuel": one of ' + json.dumps(FUELS)
        + ', "capacity_mw": number, "start": "YYYY-MM-DD" or "YYYY-MM-DD HH:MM", "end": same '
        'format, "planned": one of ' + json.dumps(PLANNED) + ', "cause": short string}]}'
    )  # fmt: skip
