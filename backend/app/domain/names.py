"""Student name extraction (from several sources) and comparison.

Parents are contacts; the student is identified only by name fields that vary by source.
The comparison is deliberately coarse - EXACT / SIMILAR / DIFFERENT / MISSING - because
the decision rules, not a magic similarity score, decide what happens with each level.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from itertools import permutations, product
from typing import Any

from rapidfuzz.distance import OSA

# Ordered by trust: the legal name (from official documents) is authoritative.
LEGAL, FIRST_LAST, STUDENT_NAME, TITLE, COMMENTS = (
    "student_legal_name",
    "student_first_name + student_last_name",
    "student_name",
    "title",
    "comments",
)

_MARKER = re.compile(
    r"\b(?:student|child|kid)(?:'s)?(?:\s+(?:full\s+)?name)?\s*[:\-\u2013\u2014]\s*(?P<name>[^\n\r,;()|]+)",
    re.IGNORECASE,
)
_APOSTROPHES = re.compile(r"['\u2019`]")
_LETTER_RUNS = re.compile(r"[^\W\d_]+")
_MAX_NAME_TOKENS = 5


class NameMatch(StrEnum):
    EXACT = "EXACT"
    SIMILAR = "SIMILAR"
    DIFFERENT = "DIFFERENT"
    MISSING = "MISSING"


_RANK = {NameMatch.EXACT: 3, NameMatch.SIMILAR: 2, NameMatch.DIFFERENT: 1}


@dataclass(frozen=True, slots=True)
class StudentName:
    raw: str
    source: str
    tokens: tuple[str, ...]

    def to_dict(self) -> dict[str, str]:
        return {"value": self.raw, "source": self.source}


@dataclass(frozen=True, slots=True)
class NameComparison:
    result: NameMatch
    incoming: StudentName | None
    existing: StudentName | None
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "result": self.result.value,
            "incoming": self.incoming.to_dict() if self.incoming else None,
            "existing": self.existing.to_dict() if self.existing else None,
            "detail": self.detail,
        }


def tokenize(raw: str) -> tuple[str, ...]:
    text = unicodedata.normalize("NFKD", raw)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = _APOSTROPHES.sub("", text.casefold())
    return tuple(_LETTER_RUNS.findall(text))


def _make(raw: Any, source: str) -> StudentName | None:
    if not isinstance(raw, str):
        return None
    tokens = tokenize(raw)
    if not tokens or len(tokens) > _MAX_NAME_TOKENS:
        return None
    return StudentName(" ".join(raw.split()), source, tokens)


def _from_free_text(text: str | None, source: str) -> list[StudentName]:
    if not text:
        return []
    found = (_make(m.group("name").strip(" .:-"), source) for m in _MARKER.finditer(text))
    return [name for name in found if name is not None]


def extract_student_names(
    custom_fields: dict[str, Any], title: str | None, comments: str | None
) -> list[StudentName]:
    """All student names a deal mentions, most trusted first, de-duplicated by tokens.

    Free text (title, comments) is only parsed after an explicit marker such as
    "Student: ..." - a generic title like "Online application" is never read as a name.
    """
    first, last = custom_fields.get("student_first_name"), custom_fields.get("student_last_name")
    split_name = " ".join(p for p in (first, last) if isinstance(p, str) and p.strip())
    candidates = [
        _make(custom_fields.get("student_legal_name"), LEGAL),
        _make(split_name, FIRST_LAST),
        _make(custom_fields.get("student_name"), STUDENT_NAME),
        *_from_free_text(title, TITLE),
        *_from_free_text(comments, COMMENTS),
    ]
    names: list[StudentName] = []
    seen: set[tuple[str, ...]] = set()
    for name in candidates:
        if name is not None and tuple(sorted(name.tokens)) not in seen:
            seen.add(tuple(sorted(name.tokens)))
            names.append(name)
    return names


def _typo_tolerance(a: str, b: str) -> int:
    shortest = min(len(a), len(b))
    if shortest < 3:
        return 0
    return 2 if shortest >= 8 else 1


def _compare_tokens(a: tuple[str, ...], b: tuple[str, ...]) -> tuple[NameMatch, str]:
    if sorted(a) == sorted(b):
        same_order = a == b
        return NameMatch.EXACT, "identical" if same_order else "identical, different word order"

    shorter, longer = sorted((a, b), key=len)
    if len(shorter) < len(longer):
        remaining = list(longer)
        for token in shorter:
            if token not in remaining:
                return NameMatch.DIFFERENT, "different names"
            remaining.remove(token)
        return NameMatch.SIMILAR, "one name is a part of the other"

    if len(a) <= _MAX_NAME_TOKENS:
        for arrangement in permutations(b):
            pairs = list(zip(a, arrangement, strict=True))
            if all(OSA.distance(x, y) <= _typo_tolerance(x, y) for x, y in pairs):
                typos = [f"{x} ~ {y}" for x, y in pairs if x != y]
                return NameMatch.SIMILAR, f"probable typo ({', '.join(typos)})"
    return NameMatch.DIFFERENT, "different names"


def compare_names(incoming: list[StudentName], existing: list[StudentName]) -> NameComparison:
    if not incoming or not existing:
        side = "application" if not incoming else "existing deal"
        both = not incoming and not existing
        detail = "no student name on either deal" if both else f"no student name on the {side}"
        return NameComparison(
            NameMatch.MISSING,
            incoming[0] if incoming else None,
            existing[0] if existing else None,
            detail,
        )

    legal_in = [n for n in incoming if n.source == LEGAL]
    legal_ex = [n for n in existing if n.source == LEGAL]
    pool = product(legal_in, legal_ex) if legal_in and legal_ex else product(incoming, existing)

    best: NameComparison | None = None
    for a, b in pool:
        result, detail = _compare_tokens(a.tokens, b.tokens)
        if best is None or _RANK[result] > _RANK[best.result]:
            best = NameComparison(result, a, b, f"'{a.raw}' vs '{b.raw}': {detail}")
    assert best is not None
    return best
