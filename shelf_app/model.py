"""Plain data shared by readers, store and composer. Nothing here touches disk or the database."""
from __future__ import annotations

import base64
import dataclasses as dc
import json
import struct
from typing import Any


OUTCOMES = frozenset({"ok", "partial", "no_preview", "over_budget", "unsupported", "unreadable", "metadata_only",
                      "timeout", "quarantined"})
WIRE_JSON_MAX = 1_000_000
WIRE_CLAIMS_MAX, WIRE_FACTS_MAX, WIRE_WARNINGS_MAX, WIRE_TEXT_MAX = 100, 40, 20, 4096
WIRE_COVER_BYTES, WIRE_COVER_EDGE = 4_000_000, 2048
WIRE_FACT_ITEMS_MAX = 500
COVER_LABELS = (None, "Illustration", "Approximate")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _text(value: Any, limit: int) -> str:
    if type(value) is not str or len(value) > limit:
        raise ValueError("expected a short string")
    return value


def _scalar(value: Any) -> Any:
    """A fact is a scalar, a short list of strings (archive members) or a small string-to-number map (skipped counts)."""
    if value is None or type(value) in (bool, int, float):
        return value
    if type(value) is list:
        if len(value) > WIRE_FACT_ITEMS_MAX:
            raise ValueError("fact list too long")
        return [_text(v, 300) for v in value]
    if type(value) is dict:
        if len(value) > 40:
            raise ValueError("fact map too large")
        return {_text(k, 60): _scalar_leaf(v) for k, v in value.items()}
    return _text(value, 500)


def _scalar_leaf(value: Any) -> Any:
    if value is None or type(value) in (bool, int, float):
        return value
    return _text(value, 300)


def _wire_cover(data: dict[str, Any]) -> "Cover | None":
    """A cover must be a real, modestly sized PNG: the UI process will decode it."""
    if not data["cover"]:
        return None
    if data["cover_label"] not in COVER_LABELS:
        raise ValueError("bad cover label")
    png = base64.b64decode(_text(data["cover"], WIRE_COVER_BYTES * 2), validate=True)
    if len(png) > WIRE_COVER_BYTES or png[:8] != PNG_SIGNATURE or png[12:16] != b"IHDR":
        raise ValueError("cover is not a PNG")
    width, height = struct.unpack(">II", png[16:24])
    if not (0 < width <= WIRE_COVER_EDGE and 0 < height <= WIRE_COVER_EDGE):
        raise ValueError("cover dimensions out of range")
    return Cover(png, _text(data["cover_source"], 300), data["cover_label"])


class ReaderError(Exception):
    """A reader hit a budget or a damaged input. `code` is one of the Evidence outcomes."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dc.dataclass(frozen=True)
class Claim:
    """One statement a reader can defend, with the rule (`basis`) and line that support it."""

    field: str
    text: str
    basis: str
    line: int | None = None


@dc.dataclass(frozen=True)
class Cover:
    png: bytes
    source: str  # plain-language reason this image was chosen
    label: str | None = None  # "Illustration" or "Approximate" when the image is not the real thing


@dc.dataclass(frozen=True)
class Evidence:
    reader: str
    # ok | no_preview | over_budget | unsupported | unreadable | metadata_only | timeout | quarantined
    outcome: str
    claims: tuple[Claim, ...] = ()
    cover: Cover | None = None
    facts: dict[str, Any] = dc.field(default_factory=dict)
    warnings: tuple[str, ...] = ()

    def first(self, field_name: str) -> Claim | None:
        return next((c for c in self.claims if c.field == field_name), None)

    def to_json(self) -> str:
        """Everything except the cover bytes, which are stored separately."""
        return json.dumps(
            {"claims": [dc.asdict(c) for c in self.claims], "facts": self.facts, "warnings": list(self.warnings)},
            ensure_ascii=False, sort_keys=True,
        )

    def to_wire(self) -> dict[str, Any]:
        """JSON-safe form for the worker pipe: the stored JSON plus the cover as base64."""
        cover = self.cover
        return {"reader": self.reader, "outcome": self.outcome, "json": self.to_json(),
                "cover": base64.b64encode(cover.png).decode("ascii") if cover else None,
                "cover_source": cover.source if cover else None, "cover_label": cover.label if cover else None}

    @classmethod
    def from_wire(cls, data: dict[str, Any]) -> "Evidence":
        """Rebuild what `to_wire` sent, checking every field: the worker reads hostile files, so its reply is untrusted.

        Raises ValueError on anything malformed, oversized or of the wrong type; the caller treats that as a failed reader.
        """
        if not isinstance(data, dict):
            raise ValueError("reply is not an object")
        reader, outcome = _text(data["reader"], 40), data["outcome"]
        if outcome not in OUTCOMES:
            raise ValueError("unknown outcome")
        body = json.loads(_text(data["json"], WIRE_JSON_MAX))
        claims_in, facts, warnings = body["claims"], body["facts"], body["warnings"]
        if not (isinstance(claims_in, list) and len(claims_in) <= WIRE_CLAIMS_MAX and isinstance(facts, dict)
                and len(facts) <= WIRE_FACTS_MAX and isinstance(warnings, list) and len(warnings) <= WIRE_WARNINGS_MAX):
            raise ValueError("bad shape")
        claims = []
        for c in claims_in:
            if not isinstance(c, dict) or set(c) != {"field", "text", "basis", "line"}:
                raise ValueError("bad claim")
            line = c["line"]
            if line is not None and (type(line) is not int or line < 0):
                raise ValueError("bad line")
            claims.append(Claim(_text(c["field"], 40), _text(c["text"], WIRE_TEXT_MAX), _text(c["basis"], 60), line))
        clean_facts = {_text(k, 40): _scalar(v) for k, v in facts.items()}
        return cls(reader, outcome, tuple(claims), _wire_cover(data), clean_facts,
                   tuple(_text(w, WIRE_TEXT_MAX) for w in warnings))

    @classmethod
    def from_json(cls, reader: str, outcome: str, text: str, cover: Cover | None = None) -> "Evidence":
        data = json.loads(text)
        return cls(reader, outcome, tuple(Claim(**c) for c in data["claims"]), cover,
                   data["facts"], tuple(data["warnings"]))


@dc.dataclass(frozen=True)
class Outcome:
    ok: bool
    reason: str = ""
