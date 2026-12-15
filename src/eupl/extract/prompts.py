"""Versioned extraction prompts. A version is never edited after a run: a change is a new one.

v1 is the plain baseline: the task and the schema, nothing else. v2 is written only from
the error categories on the dev split of tasks (a) and (b) (reports/tables/
partb_errors_dev.csv), never from test items or news.
"""

from __future__ import annotations

from eupl.extract.schema import schema_text

SYSTEM_V1 = "You extract power-market events from texts and answer with JSON only."

USER_V1 = """Extract the power plant, grid or market event reported in the text below.

Answer with one JSON object in exactly this format:
{schema}

TEXT:
<<<
{text}
>>>"""

# v2: each rule answers one dev error kind of v1 (partb_errors_dev.csv, 2026-12-15).
SYSTEM_V2 = (
    "You extract power-market events from texts and answer with JSON only. You copy facts "
    "that the text states; you never guess, infer or fill in missing values."
)

USER_V2 = """Extract the power plant, grid or market event reported in the text below.

Rules:
1. has_event is true if the text reports a concrete unavailability, outage, maintenance,
   limitation, closure or market event; false for plans, policy, reports and statistics.
   If has_event is false, events is [].
2. Use null for every field the text does not state. Never write "unknown", "", "n/a" or
   a placeholder in start, end or capacity_mw.
3. start and end: only if a calendar date is written in the text. Format "YYYY-MM-DD HH:MM"
   when a time is given with the date, else "YYYY-MM-DD". A time without a date is not
   enough: use null. Keep the time as written (local time); do not convert time zones.
4. capacity_mw: the capacity lost or unavailable, in MW. If the text gives only the
   remaining or available capacity, use null; do not compute a difference.
5. fuel: if the text has a fuel type field, map that field exactly ("Other" -> "other",
   "Fossil Gas" -> "gas", "Hydro Pumped Storage" -> "pumped_storage", "-" -> null), even if
   the unit name suggests another fuel. Without such a field, use a fuel only if the text
   names it.
6. planned: "planned" or "unplanned" only if the text says so (e.g. planned, scheduled,
   maintenance, revision; or unplanned, failure, fault, trip); otherwise null.
7. event_type follows planned: planned -> "planned_maintenance", unplanned ->
   "unplanned_outage", unless the text clearly reports a closure, a grid event or a market
   event.

Answer with one JSON object in exactly this format:
{schema}

TEXT:
<<<
{text}
>>>"""

PROMPTS = {"extract_v1": (SYSTEM_V1, USER_V1), "extract_v2": (SYSTEM_V2, USER_V2)}


def build(version: str, text: str) -> tuple[str, str]:
    """Return ``(system, user)`` for one item and prompt version."""
    system, user = PROMPTS[version]
    return system, user.format(schema=schema_text(), text=text)
