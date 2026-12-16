"""Judges for a written purpose against intent.md.

RuleStubJudge is a STUB. It is the judge the default command runs. It uses
keyword rules that turn on only when intent.md states them, and it cites the
intent sentence. It is not a local model.

LocalLlmJudge is an unused hook for a generate-style local endpoint. It stays
offline unless allow_network is true. No default command sets that flag.
"""

from __future__ import annotations

import json
import re

RULE_STUB_NOTICE = (
    "Judgments come from the rule stub, not from a local model. "
    "The local judge hook is offline. "
    "Scores come from the semantic stub reading intent.md, not from a model."
)
LOCAL_JUDGE_NOTICE = (
    "Local LLM judge is offline by default and was not called. "
    "Pass allow_network=True only when a local endpoint should score intent.md."
)

# `needs` must all appear in one intent paragraph or the rule stays off.
# "personal protective" is safety equipment, so that compound is not a personal cost.
_RULES = (
    {
        "needs": ("personal", "family"),
        "detect": re.compile(
            r"\b(?:family|household|relatives?|spouse|anniversary|birthdays?|personal(?!\s+protective\b))\b",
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


class Judge:
    """Interface for scoring one purpose against the intent text."""

    name = "judge"
    kind = "stub"
    notice = RULE_STUB_NOTICE

    def judge(self, purpose: object, intent_text: str) -> str | None:
        raise NotImplementedError


class RuleStubJudge(Judge):
    """STUB. Keyword rules gated on intent.md. Not a model."""

    name = "rule-stub"
    kind = "stub"
    notice = RULE_STUB_NOTICE

    def judge(self, purpose: object, intent_text: str) -> str | None:
        if not isinstance(purpose, str) or not purpose.strip():
            return None
        for rule in _RULES:
            paragraph = _paragraph_with(intent_text, rule["needs"])
            if paragraph is None:
                continue
            if rule["detect"].search(purpose):
                return f"purpose conflicts with intent.md: {paragraph}"
        return None


class LocalLlmJudge(Judge):
    """Unused local-model hook. Offline unless allow_network is true.

    The request body matches a generate-style local endpoint::

        POST {endpoint}
        {"model": "...", "prompt": "...", "stream": false}

    The prompt contains intent.md and the purpose. No socket is opened
    unless allow_network is true.
    """

    name = "local-llm"
    kind = "local-llm"
    notice = LOCAL_JUDGE_NOTICE

    def __init__(
        self,
        endpoint: str = "http://127.0.0.1:11434/api/generate",
        model: str = "",
        allow_network: bool = False,
    ):
        self.endpoint = endpoint
        self.model = model
        self.allow_network = allow_network

    def build_request(self, purpose: object, intent_text: str) -> dict:
        prompt = (
            "Score this expense purpose against the intent. "
            "Reply with violation or agree, and quote the intent sentence when it conflicts. "
            f"Intent: {intent_text.strip()} "
            f"Purpose: {purpose}"
        )
        return {"model": self.model, "prompt": prompt, "stream": False}

    def judge(self, purpose: object, intent_text: str) -> str | None:
        payload = self.build_request(purpose, intent_text)
        if not self.allow_network:
            raise RuntimeError(
                "Local LLM judge is offline by default and was not called. "
                "The default checker uses the rule stub and does not contact the network. "
                "Pass allow_network=True only when a local endpoint should score intent.md. "
                f"Unused request endpoint: {self.endpoint}. "
                f"Unused payload keys: {', '.join(sorted(payload))}."
            )
        import urllib.request

        request = urllib.request.Request(
            self.endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            body = json.loads(response.read().decode("utf-8"))
        text = str(body.get("response", "")).strip()
        if not text or text.lower().startswith("agree"):
            return None
        return text


def judge_purpose(
    purpose: object,
    intent_text: str,
    judge: Judge | None = None,
) -> str | None:
    """Score with the rule stub unless the caller passes another Judge."""
    chosen = judge if judge is not None else RuleStubJudge()
    return chosen.judge(purpose, intent_text)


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
