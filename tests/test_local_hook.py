"""The local HTTP decision hook does not run unless a caller opts in."""

from pathlib import Path

from loop.checklist.carry import load_checklist
from loop.runner.decision import LocalHttpDecisionNode

ROOT = Path(__file__).resolve().parents[1]


def test_local_hook_builds_a_request_and_does_not_call_out():
    checklist = load_checklist(ROOT / "loop" / "checklist" / "template.yaml")
    node = LocalHttpDecisionNode()
    case = {
        "expense_id": "EXP-0001",
        "amount": 10,
        "business_purpose": "Printer paper for the operations desk",
    }
    payload = node.build_request(case, checklist)
    assert payload["stream"] is False
    assert "prompt" in payload
    assert "semantic_signals" not in payload["prompt"]
    assert node.allow_network is False
    try:
        node.decide(case, checklist, {}, {})
    except RuntimeError as exc:
        message = str(exc)
    else:
        raise AssertionError("the local hook contacted something or returned a decision")
    assert "do not contact the network" in message
    assert "deterministic stub" in message
