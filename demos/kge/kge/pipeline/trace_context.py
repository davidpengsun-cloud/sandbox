"""The safe identifier and agent vocabulary for question telemetry."""
import re
from datetime import datetime, timezone

AGENTS = frozenset({"kge_http", "kge_mcp", "context_ask", "context_playground", "discover_ask", "cerebro"})
HEX_TRACE = re.compile(r"[0-9a-f]{32}\Z")
HEX_SPAN = re.compile(r"[0-9a-f]{16}\Z")
SESSION = re.compile(r"(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|conv-[0-9]{1,20})\Z")
CARD_SPAN = "kge.card"
"""A card for a declared term family, as one span in its question's trace (#709): the family's id, the event and,
for a pick, the member's id and whether it is the family's declared default. Ids from the pack alone."""
CARD_EVENTS = frozenset({"shown", "picked"})
CARD_ID = re.compile(r"[A-Za-z0-9_.:-]{1,64}\Z")
CARD_KEYS = frozenset({"kge.card.family", "kge.card.event", "kge.card.member", "kge.card.default"})
SPAN_NAME = re.compile(r"(?:kge(?:\.[a-z_]+)+|[A-Z]{3,7}(?: /[A-Za-z0-9_/{}:.-]{0,120})?|span)\Z")


def card_event(name: object, attributes: object) -> dict | None:
    """A span's card event, {family, event, member, default}, where it is a whole one: the card span's name, a family
    id and an event, with a member id and the default flag for a pick and neither for a card shown; else None."""
    if name != CARD_SPAN or not isinstance(attributes, dict):
        return None
    family, event = attributes.get("kge.card.family"), attributes.get("kge.card.event")
    member, default = attributes.get("kge.card.member"), attributes.get("kge.card.default")
    if not isinstance(family, str) or not CARD_ID.fullmatch(family) or not isinstance(event, str) or event not in CARD_EVENTS:
        return None
    if event == "shown":
        return {"family": family, "event": event, "member": None, "default": None} if member is None and default is None else None
    if not isinstance(member, str) or not CARD_ID.fullmatch(member) or not isinstance(default, bool):
        return None
    return {"family": family, "event": event, "member": member, "default": default}


def instant(value: str) -> datetime:
    """Parse an ISO timestamp, treating date-only values as UTC midnight."""
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return (parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
