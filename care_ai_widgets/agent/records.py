"""Turns CARE's records into what the model gets to read."""

import json
import re
from datetime import datetime, timedelta

from django.utils import timezone

EMPTY = [None, "", [], {}]
TIMESTAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d(\.\d+)?)?(Z|[+-]\d\d:\d\d)")


def now_minus(*, hours: int = 0, days: int = 0) -> datetime:
    return timezone.now() - timedelta(hours=hours, days=days)


def serialize_list(spec_cls, records, limit: int) -> dict:
    """Serialize a queryset or list via a Care ReadSpec, capped at `limit` rows."""
    rows = list(records[: limit + 1])
    items = [slim(spec_cls.serialize(row).to_json()) for row in rows[:limit]]
    return {"items": items, "count": len(items), "truncated": len(rows) > limit}


def slim(record):
    """The record without empty fields, and with only the names of the staff in it.

    CARE describes a user with contact and account details, up to three times a row.
    """
    return without(EMPTY, _name_users(record))


def in_local_time(value):
    """CARE writes times in UTC. The model compares them with the clock on the wall, and quotes their dates."""
    if isinstance(value, dict):
        return {key: in_local_time(item) for key, item in value.items()}
    if isinstance(value, list):
        return [in_local_time(item) for item in value]
    if isinstance(value, str) and TIMESTAMP.fullmatch(value):
        return timezone.localtime(datetime.fromisoformat(value)).isoformat(timespec="minutes")
    return value


def without(unwanted: list, value):
    if isinstance(value, dict):
        cleaned = {key: without(unwanted, item) for key, item in value.items()}
        return {key: item for key, item in cleaned.items() if item not in unwanted}
    if isinstance(value, list):
        return [without(unwanted, item) for item in value]
    return value


def _name_users(value):
    if isinstance(value, dict):
        if "username" in value:
            names = (value.get(part) for part in ("prefix", "first_name", "last_name", "suffix"))
            return " ".join(filter(None, names)) or value["username"]
        return {key: _name_users(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_name_users(item) for item in value]
    return value


def fit(result: dict, room: int) -> str:
    """The result as text of at most `room` bytes. Rows come newest first, so the oldest are left out."""
    text = to_text(result)
    while _size(text) > room:
        rows = result.get("items")
        if not rows:
            return to_text({"error": "There is no room left for this. Answer from what you have."})
        rows = rows[: min(len(rows) - 1, len(rows) * max(room, 0) // _size(text))]
        result = {**result, "items": rows, "count": len(rows), "truncated": True}
        text = to_text(result)
    return text


def to_text(result: dict) -> str:
    return json.dumps(result, ensure_ascii=False, separators=(",", ":"), default=str)


def _size(text: str) -> int:
    """In bytes, once it is quoted inside the conversation."""
    return len(json.dumps(text, ensure_ascii=False).encode())
