"""Decision nodes.

The dry run and the three-run loop use StubDecisionNode. LocalHttpDecisionNode
is a hook for a generate-style local HTTP endpoint (an Ollama-style
`/api/generate` payload). Constructing it does not open a connection, and
decide() does not touch the network unless allow_network=True. Nothing in
the default commands sets that flag.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from loop.runner.rules import Issue, inspect

STUB_NAME = "deterministic-stub"
STUB_NOTICE = (
    "Decisions in this run come from the deterministic stub, not from a local model."
)

CONTROL_ORDER = (
    "validate_required_fields",
    "coerce_types",
    "validate_field_mapping",
    "reject_duplicates",
    "escalate_pii",
    "second_approver_gate",
    "reject_out_of_range",
    "rate_limit_submissions",
    "require_failure_handoff",
)


@dataclass
class Decision:
    disposition: str
    handoff: dict | None
    steps: list[dict] = field(default_factory=list)
    issue: Issue | None = None


class StubDecisionNode:
    """Checklist-driven stand-in for a local model. Fully deterministic."""

    name = STUB_NAME
    kind = "stub"

    def decide(self, case: dict, checklist, context: dict, policy: dict) -> Decision:
        controls = checklist.control_ids()
        steps = [
            {"control": control, "enabled": control in controls}
            for control in CONTROL_ORDER
        ]
        issue = inspect(case, policy, context, controls=controls)
        if issue is None:
            steps.append(
                {
                    "result": "no mechanical issue under the enabled controls",
                    "disposition": "approve",
                }
            )
            return Decision(disposition="approve", handoff=None, steps=steps, issue=None)
        handoff = None
        if "require_failure_handoff" in controls:
            handoff = {"reason": issue.cause, "next_owner": issue.next_owner}
            steps.append(
                {
                    "result": issue.cause,
                    "disposition": issue.disposition,
                    "cause_code": issue.cause_code,
                    "handoff": True,
                }
            )
        else:
            steps.append(
                {
                    "result": issue.cause,
                    "disposition": issue.disposition,
                    "cause_code": issue.cause_code,
                    "handoff": False,
                }
            )
        return Decision(
            disposition=issue.disposition,
            handoff=handoff,
            steps=steps,
            issue=issue,
        )


class LocalHttpDecisionNode:
    """Optional local model hook. Not used by the default commands.

    The request body matches a generate-style local endpoint::

        POST {endpoint}
        {"model": "...", "prompt": "...", "stream": false}

    The default endpoint is http://127.0.0.1:11434/api/generate. No socket is
    opened unless allow_network is true.
    """

    name = "local-http"
    kind = "local-http"

    def __init__(
        self,
        endpoint: str = "http://127.0.0.1:11434/api/generate",
        model: str = "",
        allow_network: bool = False,
    ):
        self.endpoint = endpoint
        self.model = model
        self.allow_network = allow_network

    def build_request(self, case: dict, checklist) -> dict:
        controls = sorted(checklist.control_ids())
        prompt = (
            "Decide approve, reject, or escalate for this expense. "
            "Use only the case and the enabled controls. "
            f"Controls: {', '.join(controls)}. "
            f"Case: {json.dumps(case, ensure_ascii=False, sort_keys=True)}"
        )
        return {"model": self.model, "prompt": prompt, "stream": False}

    def decide(self, case: dict, checklist, context: dict, policy: dict) -> Decision:
        payload = self.build_request(case, checklist)
        if not self.allow_network:
            raise RuntimeError(
                "Local HTTP decision node is not enabled. "
                "Default commands use the deterministic stub and do not contact the network. "
                "Pass allow_network=True only when a local endpoint should be called. "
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
        disposition = str(body.get("disposition", "")).strip().lower()
        if disposition not in {"approve", "reject", "escalate"}:
            raise RuntimeError(
                "local endpoint did not return disposition approve, reject, or escalate"
            )
        handoff = body.get("handoff")
        return Decision(disposition=disposition, handoff=handoff, steps=[{"local_http": True}])
