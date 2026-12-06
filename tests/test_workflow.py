import json

import pytest
from langchain_core.messages import ToolMessage

from fakes import ScriptedModel, call, say
from inventory_agent.tools import Env
from inventory_agent.workflow import run_workflow


def never(summary):
    raise AssertionError("the approver must not be called for read tools")


def results(messages):
    return [json.loads(m.content) for m in messages if isinstance(m, ToolMessage)]


def wrap(agent_script, plans=None):
    """FAKE model for tests only. The planner and the agent share one scripted model."""
    plans = list(plans or ["1. check stock\n2. summarise"])

    def script(messages):
        if messages[0].content.startswith("PLANNER:"):
            return say(plans.pop(0) if len(plans) > 1 else plans[0])
        return agent_script(messages)
    return script


def test_simple_path_and_state():
    def agent(m):
        return say("done") if results(m) else call("check_stock", {"sku": "SKU-1001"})
    res = run_workflow(ScriptedModel(wrap(agent)), "q", never)
    assert res["nodes"] == ["plan", "agent", "tools", "agent", "finish"]
    assert res["stop_reason"] == "completed" and res["answer"] == "done"
    assert res["checked"]["SKU-1001"]["stock"]["on_hand"] == 12
    assert (res["steps"], res["tool_calls"], res["replans"]) == (2, 1, 0)


def test_plan_is_stored_and_shown_to_the_agent():
    model = ScriptedModel(wrap(lambda m: say("ok"), plans=["1. look at SKU-1001\n2. report"]))
    res = run_workflow(model, "q", never)
    agent_calls = [m for m in model.seen if not m[0].content.startswith("PLANNER:")]
    assert "look at SKU-1001" in agent_calls[0][0].content
    assert res["plan_history"] == [["look at SKU-1001", "report"]]


def test_tool_failure_triggers_a_replan_and_a_new_plan():
    def agent(m):
        return say("skipped SKU-3001") if results(m) else call("analyze_sales", {"sku": "SKU-3001", "days": 30})
    model = ScriptedModel(wrap(agent, plans=["1. analyse SKU-3001", "1. skip SKU-3001 and report"]))
    res = run_workflow(model, "q", never)
    assert res["nodes"] == ["plan", "agent", "tools", "replan", "agent", "finish"]
    assert res["replans"] == 1 and res["plan_history"][1] == ["skip SKU-3001 and report"]
    assert res["failed"][0]["error"] == "no_sales_data"
    assert res["checked"]["SKU-3001"]["sales"] == {"error": "no_sales_data"}


def test_replans_are_limited():
    def agent(m):
        n = len(results(m))
        return say("done") if n >= 5 else call("analyze_sales", {"sku": "SKU-3001", "days": n + 1})
    res = run_workflow(ScriptedModel(wrap(agent)), "q", never)
    assert res["replans"] == 2 and res["nodes"].count("replan") == 2 and res["stop_reason"] == "completed"


def test_denied_approval_is_not_a_failure_and_saves_nothing(tmp_path):
    def agent(m):
        return say("nothing saved") if results(m) else call(
            "create_restock_draft", {"items": [{"sku": "SKU-1001", "quantity": 42}]})
    res = run_workflow(ScriptedModel(wrap(agent)), "plan", lambda s: False, env=Env(out_dir=tmp_path))
    assert res["trace"][0]["result"]["error"] == "approval_denied"
    assert "replan" not in res["nodes"] and res["drafts"] == [] and list(tmp_path.iterdir()) == []


def test_approved_draft_is_recorded_in_the_state(tmp_path):
    def agent(m):
        return say("saved") if results(m) else call(
            "create_restock_draft", {"items": [{"sku": "SKU-1001", "quantity": 42}]})
    res = run_workflow(ScriptedModel(wrap(agent)), "plan", lambda s: True, env=Env(out_dir=tmp_path))
    assert len(res["drafts"]) == 1 and len(list(tmp_path.glob("DRAFT-*.json"))) == 1


def test_step_limit_stops_the_run():
    skus = ["SKU-1001", "SKU-1002", "SKU-1003"]
    res = run_workflow(ScriptedModel(wrap(lambda m: call("check_stock", {"sku": skus[len(results(m)) % 3]}))),
                       "q", never, max_steps=3)
    assert res["stop_reason"] == "step_limit" and res["steps"] == 3 and res["tool_calls"] == 3
    assert res["answer"] is None and res["nodes"][-1] == "finish"


def test_tool_call_limit_stops_and_refuses_the_rest():
    from langchain_core.messages import AIMessage
    five = AIMessage(content="", tool_calls=[
        {"name": "check_stock", "args": {"sku": f"SKU-100{i}"}, "id": f"t{i}", "type": "tool_call"}
        for i in range(1, 6)])
    model = ScriptedModel(wrap(lambda m: five))
    res = run_workflow(model, "q", never, max_tool_calls=2)
    refused = [t for t in res["trace"] if t["result"].get("error") == "tool_call_limit"]
    assert res["stop_reason"] == "tool_call_limit" and res["tool_calls"] == 2
    assert len(res["trace"]) == 5 and len(refused) == 3


def test_repeating_the_same_call_stops_the_run():
    res = run_workflow(ScriptedModel(wrap(lambda m: call("check_stock", {"sku": "SKU-1001"}))), "q", never)
    assert res["stop_reason"] == "repeated_call" and res["tool_calls"] == 3 and res["steps"] == 4


def test_model_failure_is_a_stop_reason_not_an_exception():
    class Broken:
        def bind_tools(self, tools):
            return self

        def invoke(self, messages):
            raise TimeoutError("boom")
    res = run_workflow(Broken(), "q", never)
    assert res["stop_reason"] == "model_error" and "TimeoutError" in res["error"]
    assert res["nodes"] == ["plan", "finish"]