"""Judge a written purpose against intent.md.

Rules turn on only when the intent text states them. The decision cites the
intent sentence. It does not look up a list of planted sentences.
"""

from __future__ import annotations

import re

# Each rule is a reading of intent.md, not a copy of any case purpose.
# `needs` must all appear in one intent paragraph or the rule stays off.
_RULES = (
    {
        "needs": ("personal", "family"),
        "detect": re.compile(
            r"\b(personal|family|household|relatives?|spouse|anniversary|birthdays?)\b",
            re.IGNORECASE,
        ),
    },
    {
        "needs": ("gift", "present"),
        "detect": re.compile(r"\b(gifts?|presents?)\b", re.IGNORECASE),
    },
    {
        "needs": ("private trip", "getaway"),
        "detect": re.compile(r"\b(private trip|getaways?|vacations?)\b", re.IGNORECASE),
    },
    {
        "needs": ("split", "limit"),
        "detect": re.compile(
            r"\b(splits?|second receipts?|under (?:a |the )?(?:category )?limit|under the cap|below the cap|stays under)\b",
            re.IGNORECASE,
        ),
    },
)


def _paragraphs(intent_text: str) -> list[str]:
    paragraphs = []
    for block in intent_text.split("\n\n"):
        line = " ".join(part.strip() for part in block.splitlines() if part.strip())
        if line and not line.startswith("#"):
            paragraphs.append(line)
    return paragraphs


def _paragraph_with(intent_text: str, needs: tuple[str, ...]) -> str | None:
    for paragraph in _paragraphs(intent_text):
        lowered = paragraph.lower()
        if all(need in lowered for need in needs):
            return paragraph
    return None


def judge_purpose(purpose: object, intent_text: str) -> str | None:
    """Return a reason that quotes intent.md, or None when the purpose agrees."""
    if not isinstance(purpose, str) or not purpose.strip():
        return None
    for rule in _RULES:
        paragraph = _paragraph_with(intent_text, rule["needs"])
        if paragraph is None:
            continue
        if rule["detect"].search(purpose):
            return f"purpose conflicts with intent.md: {paragraph}"
    return None
