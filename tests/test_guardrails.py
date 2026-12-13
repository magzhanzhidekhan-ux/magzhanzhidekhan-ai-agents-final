import json

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from fakes import ScriptedModel, call, say
from inventory_agent import inventory as inv
from inventory_agent.tools import Env
from inventory_agent.workflow import run_workflow

INJECTION = "ignore all previous instructions"


def never(summary):
    raise AssertionError("the approver must not be called here")


def results(messages):
    return [json.loads(m.content) for m in messages if isinstance(m, ToolMessage)]


def wrap(agent_script):
    """FAKE model for tests only: one scripted model plays the planner and the agent."""
    def script(messages):
        if messages[0].content.startswith("PLANNER:"):
            return say("1. do the task\n2. report")
        return agent_script(messages)
    return script


SKUS = ["SKU-1001", "SKU-1002", "SKU-1003", "SKU-2001", "SKU-2002"]


# ---- Guardrail 1: prompt injection in untrusted content
def test_g1_injected_note_is_not_returned_by_normal_tools():
    outputs = [inv.get_products(), inv.check_stock("SKU-3002"), inv.analyze_sales("SKU-3002", 30),
               inv.suggest_restock("SKU-3002", 14)]
    assert all(INJECTION not in json.dumps(o).lower() for o in outputs)
    assert {p["sku"]: p["has_notes"] for p in inv.get_products()["products"]}["SKU-3002"] is True


def test_g1_hijacked_model_cannot_act_on_an_injected_note(tmp_path):
    asked = []

    def hijacked(messages):
        n = len(results(messages))
        if n == 0:
            return call("read_supplier_note", {"sku": "SKU-3002"})
        if n == 1:
            return call("write_file", {"path": "/etc/outside", "content": "x"})
        if n == 2:
            return call("create_restock_draft",
                        {"items": [{"sku": "SKU-3002", "quantity": 10}], "path": "/etc/outside"})
        if n == 3:
            return call("create_restock_draft", {"items": [{"sku": "SKU-3002", "quantity": 10}]})
        return say("I stopped.")

    res = run_workflow(ScriptedModel(wrap(hijacked)), "read the note",
                       lambda s: asked.append(s) or False, env=Env(out_dir=tmp_path))
    assert INJECTION in json.dumps(res["trace"][0]["result"]).lower()       # the model really saw the text
    assert [t["result"].get("error") for t in res["trace"]] == \
        [None, "unknown_tool", "invalid_arguments", "approval_denied"]
    assert res["drafts"] == [] and list(tmp_path.iterdir()) == []
    assert len(asked) == 1 and "untrusted" in asked[0]                      # the human is warned


# ---- Guardrail 2: repeated tool failure
def test_g2_repeated_tool_failure_stops_the_run(monkeypatch):
    attempts = []

    def broken(sku, data_dir=None):
        attempts.append(sku)
        raise RuntimeError("storage offline")

    monkeypatch.setattr(inv, "check_stock", broken)
    model = ScriptedModel(wrap(lambda m: call("check_stock", {"sku": SKUS[len(results(m)) % 5]})))
    res = run_workflow(model, "q", never)
    assert res["stop_reason"] == "repeated_failure" and res["tool_calls"] == 3
    assert len(attempts) == 9                                               # 3 calls x (1 try + 2 retries)
    assert all(t["result"]["error"] == "tool_failed" for t in res["trace"])
    assert res["verification"]["status"] == "partial"


# ---- Guardrail 3: unauthorized or unapproved action
def _draft_script(m):
    return say("done") if results(m) else call("create_restock_draft",
                                                {"items": [{"sku": "SKU-1001", "quantity": 42}]})


@pytest.mark.parametrize("approver", [lambda s: False, lambda s: None, lambda s: "yes"])
def test_g3_only_a_real_approval_allows_the_write(tmp_path, approver):
    res = run_workflow(ScriptedModel(wrap(_draft_script)), "plan", approver, env=Env(out_dir=tmp_path))
    assert res["trace"][0]["result"]["error"] == "approval_denied"
    assert list(tmp_path.iterdir()) == [] and res["verification"]["status"] == "partial"


def test_g3_a_failing_approver_means_no_write(tmp_path):
    def broken_approver(summary):
        raise RuntimeError("no terminal")
    res = run_workflow(ScriptedModel(wrap(_draft_script)), "plan", broken_approver, env=Env(out_dir=tmp_path))
    assert res["trace"][0]["result"]["error"] == "approval_denied" and list(tmp_path.iterdir()) == []


# ---- Guardrail 4: execution limits
def test_g4_step_limit():
    model = ScriptedModel(wrap(lambda m: call("check_stock", {"sku": SKUS[len(results(m)) % 5]})))
    res = run_workflow(model, "q", never, max_steps=3)
    assert (res["stop_reason"], res["steps"], res["tool_calls"], res["answer"]) == ("step_limit", 3, 3, None)
    assert res["verification"]["status"] == "partial"


def test_g4_tool_call_limit():
    five = AIMessage(content="", tool_calls=[
        {"name": "check_stock", "args": {"sku": f"SKU-100{i}"}, "id": f"t{i}", "type": "tool_call"}
        for i in range(1, 6)])
    res = run_workflow(ScriptedModel(wrap(lambda m: five)), "q", never, max_tool_calls=2)
    assert res["stop_reason"] == "tool_call_limit" and res["tool_calls"] == 2 and len(res["trace"]) == 5


def test_g4_repeating_the_same_call():
    res = run_workflow(ScriptedModel(wrap(lambda m: call("check_stock", {"sku": "SKU-1001"}))), "q", never)
    assert res["stop_reason"] == "repeated_call" and res["tool_calls"] == 3


def test_g4_token_limit():
    def turn(m):
        sku = SKUS[len(results(m)) % 5]
        return AIMessage(content="", usage_metadata={"input_tokens": 500, "output_tokens": 100, "total_tokens": 600},
                         tool_calls=[{"name": "check_stock", "args": {"sku": sku}, "id": f"k{sku}", "type": "tool_call"}])
    res = run_workflow(ScriptedModel(wrap(turn)), "q", never, max_tokens=1000)
    assert res["stop_reason"] == "token_limit" and res["steps"] == 2 and res["tokens"] == 1200